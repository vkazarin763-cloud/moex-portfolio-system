import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from portfolio_engine.models import Assessment, Direction, Evidence
from portfolio_engine.portfolio_manager import construct_target
from portfolio_engine.execution.guardrails import (
    ExecutionConfig, OrderIntent, deterministic_intent_id, validate_intent,
)

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def evidence(published=NOW - timedelta(days=1)):
    return (Evidence("issuer", published, NOW - timedelta(hours=1),
                     "https://example.invalid/report", "sha256:abc"),)


class EngineTests(unittest.TestCase):
    def assessment(self, symbol="SBER", direction=Direction.LONG, **kw):
        return Assessment(symbol, direction, D(kw.get("score", "85")),
                          D("80"), D("90"), kw.get("thesis", " устойчивый рост выручки "), evidence())

    def test_future_information_is_rejected(self):
        a = Assessment("SBER", Direction.LONG, D("80"), D("90"), D("90"), "growth",
                       evidence(NOW + timedelta(minutes=1)))
        self.assertFalse(a.eligible(NOW))

    def test_short_requires_deterioration_thesis(self):
        a = Assessment("SBER", Direction.SHORT, D("90"), D("90"), D("90"), "expensive valuation", evidence())
        self.assertFalse(a.eligible(NOW))

    def test_portfolio_residual_stays_in_cash(self):
        target = construct_target([self.assessment("SBER"), self.assessment("LKOH")], NOW)
        self.assertGreaterEqual(target.cash_weight, D("0.05"))
        self.assertLessEqual(sum((p.weight for p in target.positions), D("0")) + target.cash_weight, D("1"))

    def test_duplicate_opposite_theses_are_excluded(self):
        items = [self.assessment("SBER"), self.assessment("SBER", Direction.SHORT,
                 thesis="debt deterioration and losses")]
        target = construct_target(items, NOW)
        self.assertEqual(target.positions, ())

    def test_live_disabled_fails_closed(self):
        intent = OrderIntent("SBER@MISX", "BUY", 1, 1, D("300"), NOW,
                             True, True, True, True)
        reasons = validate_intent(intent, ExecutionConfig(), NOW)
        self.assertIn("live_trading_disabled", reasons)

    def test_stale_quote_fails_closed(self):
        intent = OrderIntent("SBER@MISX", "BUY", 1, 1, D("300"),
                             NOW - timedelta(minutes=5), True, True, True, True)
        reasons = validate_intent(intent, ExecutionConfig(live_enabled=True), NOW)
        self.assertIn("stale_or_future_quote", reasons)

    def test_idempotency_key_is_stable(self):
        args = ("account", "rebalance-1", "SBER@MISX", "BUY", 1)
        self.assertEqual(deterministic_intent_id(*args), deterministic_intent_id(*args))


if __name__ == "__main__":
    unittest.main()
