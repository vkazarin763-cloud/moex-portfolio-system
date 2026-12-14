import unittest
from datetime import datetime, timezone

from signal_hub.agents.core import AgentOpinion
from research_agents.agent_review import review_candidates


class ApprovingReviewer:
    def __init__(self):
        self.calls = 0

    def review(self, candidate):
        self.calls += 1
        return AgentOpinion(
            "test_ai", "approve", 92,
            ("Направление согласуется с предоставленными техническими данными и планом.",),
        )


def candidate(symbol="SBER@MISX"):
    now = datetime.now(timezone.utc).isoformat()
    return {
        "symbol": symbol,
        "direction": "LONG",
        "trigger": "D1_MOMENTUM_VOLUME",
        "daily_momentum_pct": 4.2,
        "volume_ratio_20d": 2.1,
        "last_h1_at": now,
        "last_d1_at": now,
        "trade_plan": {
            "available": True,
            "entry": 101.2,
            "stop": 99.2,
            "targets": [104.2, 106.2, 107.2],
            "reward_risk": [1.5, 2.5, 3.0],
            "cost_analysis": {
                "tp1_net_positive": True,
                "net_reward_risk": [1.4, 1.3, 1.5],
            },
            "quote_at": now,
            "last_closed_h1_at": now,
        },
        "technical_confirmation": {
            "h1_confirmed": True,
            "trend_confirmed": True,
            "liquidity_confirmed": True,
            "liquidity_metrics": {
                "spread_pct": 0.1,
                "active_h1_bars": 18,
                "h1_bars_checked": 20,
                "median_positive_h1_volume": 1000,
            },
            "reasons": ["H1 и D1 подтверждают направление"],
        },
    }


class IndependentAgentReviewTests(unittest.TestCase):
    def test_candidate_passes_deterministic_gates_and_ai_review(self):
        reviewer = ApprovingReviewer()
        history = {"created_at": datetime.now(timezone.utc).isoformat(),
                   "candidates": [candidate()]}
        result = review_candidates(history, reviewer=reviewer, max_reviews=3)
        item = history["candidates"][0]
        self.assertEqual(result["reviewed"], 1)
        self.assertEqual(result["approved"], 1)
        self.assertEqual(item["status"], "ai_approved_shadow_candidate")
        self.assertEqual(item["agent_review"]["status"], "approved")
        self.assertEqual(reviewer.calls, 1)

    def test_missing_trade_plan_is_blocked_before_ai(self):
        reviewer = ApprovingReviewer()
        item = candidate()
        item["trade_plan"] = {"available": False, "reason": "stale"}
        history = {"created_at": datetime.now(timezone.utc).isoformat(),
                   "candidates": [item]}
        result = review_candidates(history, reviewer=reviewer)
        self.assertEqual(result["blocked_before_ai"], 1)
        self.assertEqual(result["reviewed"], 0)
        self.assertEqual(reviewer.calls, 0)
        self.assertEqual(item["agent_review"]["status"], "blocked_before_ai")

    def test_unconfirmed_liquidity_blocks_before_ai(self):
        reviewer = ApprovingReviewer()
        item = candidate()
        item["technical_confirmation"]["liquidity_confirmed"] = False
        history = {"created_at": datetime.now(timezone.utc).isoformat(),
                   "candidates": [item]}
        result = review_candidates(history, reviewer=reviewer)
        self.assertEqual(result["blocked_before_ai"], 1)
        self.assertEqual(reviewer.calls, 0)

    def test_per_run_ai_review_limit_defers_excess_candidates(self):
        reviewer = ApprovingReviewer()
        history = {"created_at": datetime.now(timezone.utc).isoformat(),
                   "candidates": [candidate("SBER@MISX"), candidate("LKOH@MISX")]}
        result = review_candidates(history, reviewer=reviewer, max_reviews=1)
        self.assertEqual(result["reviewed"], 1)
        self.assertEqual(result["deferred"], 1)
        self.assertEqual(reviewer.calls, 1)
        self.assertEqual(history["candidates"][1]["agent_review"]["status"],
                         "deferred_review_budget")


if __name__ == "__main__":
    unittest.main()
