import unittest
from datetime import datetime, timedelta, timezone

from signal_hub.agents.core import AgentOpinion, review_candidate


class ApprovingAI:
    def review(self, candidate):
        return AgentOpinion("test_ai", "approve", 88, ("Идея подтверждена тестовым AI",))


class UncertainAI:
    def review(self, candidate):
        return AgentOpinion("test_ai", "uncertain", 30, ("Недостаточно данных",))


class AgentPipelineTests(unittest.TestCase):
    def setUp(self):
        published = datetime.now(timezone.utc) - timedelta(minutes=20)
        self.candidate = {
            "source": "test-channel",
            "source_url": "https://t.me/example/123",
            "published_at": published.isoformat(),
            "instrument": "SBER@MISX",
            "direction": "LONG",
            "horizon": "intraday",
            "raw_text": "SBER LONG, подтверждение идеи",
            "entry_price": 250.0,
            "stop_price": 245.0,
            "target_prices": [260.0],
            "trade_plan": {
                "available": True, "entry": 250.0, "stop": 245.0,
                "targets": [257.5, 260.0, 265.0], "reward_risk": [1.5, 2.0, 3.0],
                "quote_at": datetime.now(timezone.utc).isoformat(),
                "last_closed_h1_at": datetime.now(timezone.utc).isoformat(),
            },
            "technical_confirmation": {
                "h1_confirmed": True, "trend_confirmed": True,
                "liquidity_confirmed": True,
                "liquidity_metrics": {
                    "spread_pct": 0.1, "active_h1_bars": 18,
                    "h1_bars_checked": 20, "median_positive_h1_volume": 1000,
                },
            },
            "independent_sources": 1,
            "filter_result": {"score": 85},
        }

    def test_approval_requires_ai_and_technical_or_independent_confirmation(self):
        result = review_candidate(self.candidate, ApprovingAI())
        self.assertEqual(result.status, "approved")
        self.assertEqual(result.consensus, 5)

    def test_missing_liquidity_evidence_blocks_agent_approval(self):
        candidate = {**self.candidate, "idea_origin": "independent_agent_analysis",
                     "technical_confirmation": {
                         "h1_confirmed": True, "trend_confirmed": True,
                     }}
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "rejected")
        liquidity = next(op for op in result.opinions if op.agent == "liquidity_analyst")
        self.assertEqual(liquidity.verdict, "uncertain")
        self.assertTrue(liquidity.blockers)

    def test_second_independent_source_can_replace_missing_technical_confirmation(self):
        candidate = {**self.candidate,
                     "technical_confirmation": {"h1_confirmed": False, "trend_confirmed": False},
                     "independent_sources": 2}
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "approved")

    def test_equity_secondary_threshold_is_50_without_weakening_other_gates(self):
        candidate = {**self.candidate, "review_tier": "secondary",
                     "filter_result": {"score": 50}}
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "approved")

        candidate["technical_confirmation"] = {
            "h1_confirmed": True, "trend_confirmed": False
        }
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "rejected")

    def test_ai_unverified_price_claim_is_downgraded(self):
        class HallucinatingAI:
            def review(self, candidate):
                return AgentOpinion(
                    "test_ai", "approve", 95,
                    ("Указаны цена входа (12.290), стоп-лосс (12.310) и тейк-профит (12.230)",)
                )
        result = review_candidate(self.candidate, HallucinatingAI())
        self.assertEqual(result.status, "rejected")
        ai_opinion = result.opinions[-1]
        self.assertEqual(ai_opinion.verdict, "uncertain")
        self.assertLessEqual(ai_opinion.confidence, 40)
        self.assertTrue(any("неподтверждённые цены" in x for x in ai_opinion.reasons))
        self.assertTrue(ai_opinion.blockers)

    def test_unrelated_source_numbers_do_not_whitelist_ai_price_claims(self):
        candidate = {**self.candidate, "raw_text": "SBER LONG, дата 12.12.2026, контракт 2027"}
        candidate["trade_plan"] = {"available": False}
        class HallucinatingAI:
            def review(self, candidate):
                return AgentOpinion("test_ai", "approve", 95,
                                    ("Entry 12.290, stop 12.310, target 12.230",))
        result = review_candidate(candidate, HallucinatingAI())
        self.assertEqual(result.status, "rejected")
        self.assertEqual(result.opinions[-1].verdict, "uncertain")
        self.assertTrue(result.opinions[-1].blockers)

    def test_source_price_is_allowed_only_when_labelled(self):
        candidate = {**self.candidate,
                     "raw_text": "SBER LONG, вход 250, стоп 245, цель 260"}
        candidate["trade_plan"] = {"available": False}
        class SourceAwareAI:
            def review(self, candidate):
                return AgentOpinion("test_ai", "approve", 90,
                                    ("Вход 250, стоп 245, цель 260",))
        result = review_candidate(candidate, SourceAwareAI())
        # No deterministic plan still blocks risk approval; the price-claim
        # guard itself should not downgrade source-backed price statements.
        self.assertEqual(result.opinions[-1].verdict, "approve")

    def test_ai_price_claim_matching_verified_plan_is_allowed(self):
        class PlanAwareAI:
            def review(self, candidate):
                return AgentOpinion(
                    "test_ai", "approve", 90,
                    ("Цена входа 250.0, стоп 245.0, тейк-профит 260.0",)
                )
        result = review_candidate(self.candidate, PlanAwareAI())
        self.assertEqual(result.status, "approved")

    def test_ai_uncertainty_never_publishes(self):
        result = review_candidate(self.candidate, UncertainAI())
        self.assertEqual(result.status, "rejected")

    def test_invalid_stop_blocks_signal(self):
        candidate = {**self.candidate, "trade_plan": {**self.candidate["trade_plan"], "stop": 255.0}}
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "rejected")
        self.assertTrue(any("стоп" in item.lower() for item in result.reasons))

    def test_non_finite_levels_are_rejected(self):
        candidate = {**self.candidate, "trade_plan": {**self.candidate["trade_plan"], "entry": float("nan")}}
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "rejected")

    def test_short_levels_are_checked_in_the_opposite_direction(self):
        candidate = {**self.candidate, "direction": "SHORT",
                     "trade_plan": {**self.candidate["trade_plan"], "entry": 250.0,
                                    "stop": 255.0, "targets": [242.5, 240.0, 235.0]}}
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "approved")

    def test_missing_levels_are_not_fabricated_but_are_disclosed(self):
        candidate = {**self.candidate, "entry_price": None,
                     "stop_price": None, "target_prices": []}
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "approved")
        self.assertEqual(self.candidate["trade_plan"]["entry"], 250.0)

    def test_missing_trade_plan_blocks_approval(self):
        candidate = {**self.candidate, "trade_plan": {"available": False, "reason": "stale"}}
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "rejected")
        self.assertTrue(any("плана входа" in item.lower() for item in result.reasons))

    def test_two_targets_are_not_enough_for_agent_approval(self):
        plan = {**self.candidate["trade_plan"],
                "targets": [257.5, 260.0], "reward_risk": [1.5, 2.0]}
        result = review_candidate({**self.candidate, "trade_plan": plan}, ApprovingAI())
        self.assertEqual(result.status, "rejected")
        self.assertTrue(any("три индивидуальные цели" in item for item in result.reasons))

    def test_independent_scanner_uses_net_cost_gate_not_fixed_two_and_three_r(self):
        plan = {
            **self.candidate["trade_plan"],
            "targets": [252.0, 256.0, 258.0],
            "reward_risk": [0.4, 1.2, 1.6],
            "cost_analysis": {
                "tp1_net_positive": True,
                "net_reward_risk": [0.15, 1.3, 1.7],
            },
        }
        candidate = {
            **self.candidate,
            "idea_origin": "independent_agent_analysis",
            "trade_plan": plan,
            "technical_confirmation": {
                **self.candidate["technical_confirmation"],
                "liquidity_confirmed": True,
            },
        }
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "approved")
        critic = next(op for op in result.opinions if op.agent == "risk_critic")
        self.assertFalse(critic.blockers)

    def test_independent_scanner_rejects_nonpositive_net_tp1_or_weak_net_tp2(self):
        for costs in (
            {"tp1_net_positive": False, "net_reward_risk": [-0.1, 1.8, 2.0]},
            {"tp1_net_positive": True, "net_reward_risk": [0.1, 1.24, 2.0]},
        ):
            plan = {**self.candidate["trade_plan"], "cost_analysis": costs}
            candidate = {
                **self.candidate,
                "idea_origin": "independent_agent_analysis",
                "trade_plan": plan,
                "technical_confirmation": {
                    **self.candidate["technical_confirmation"],
                    "liquidity_confirmed": True,
                },
            }
            result = review_candidate(candidate, ApprovingAI())
            self.assertEqual(result.status, "rejected")
            critic = next(op for op in result.opinions if op.agent == "risk_critic")
            self.assertTrue(critic.blockers)

    def test_external_signal_keeps_legacy_two_and_three_r_gate(self):
        plan = {**self.candidate["trade_plan"], "reward_risk": [1.5, 1.9, 2.9]}
        result = review_candidate({**self.candidate, "trade_plan": plan}, ApprovingAI())
        self.assertEqual(result.status, "rejected")
        self.assertTrue(any("TP2 не ниже 2R" in item for item in result.reasons))

    def test_targets_must_be_ordered_and_reach_third_target_three_r(self):
        plan = {**self.candidate["trade_plan"],
                "targets": [260.0, 257.5, 265.0], "reward_risk": [2.0, 1.5, 3.0]}
        result = review_candidate({**self.candidate, "trade_plan": plan}, ApprovingAI())
        self.assertEqual(result.status, "rejected")
        self.assertTrue(any("последовательно" in item for item in result.reasons))

    def test_missing_ai_provider_fails_closed(self):
        class BrokenAI:
            def review(self, candidate):
                raise RuntimeError("offline")
        result = review_candidate(self.candidate, BrokenAI())
        self.assertEqual(result.status, "rejected")
        self.assertTrue(any("AI-проверка недоступна" in item
                            for item in result.opinions[-1].reasons))

    def test_unverified_instrument_and_old_signal_are_rejected(self):
        candidate = {**self.candidate, "instrument": "SBER",
                     "published_at": "2020-01-01T00:00:00Z"}
        result = review_candidate(candidate, ApprovingAI())
        self.assertEqual(result.status, "rejected")


if __name__ == "__main__":
    unittest.main()

