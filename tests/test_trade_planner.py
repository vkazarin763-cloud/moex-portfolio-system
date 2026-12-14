import unittest
from datetime import datetime, timedelta, timezone

from signal_hub.trade_planner import build_trade_plan


class TradePlannerTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
        self.bars = [
            {
                "timestamp": (self.now - timedelta(hours=30 - i)).isoformat(),
                "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0,
            }
            for i in range(30)
        ]
        self.quote = {
            "instrument": "SBER@MISX", "price": 100.0,
            "bid": 99.99, "ask": 100.01,
            "observed_at": (self.now - timedelta(minutes=2)).isoformat(),
            "source": "Finam Trade API",
        }

    def test_long_plan_uses_ask_and_valid_directional_levels(self):
        plan = build_trade_plan(self.bars, self.quote, "LONG", now=self.now)
        self.assertTrue(plan["available"], plan)
        self.assertEqual(plan["entry_basis"], "ask")
        self.assertGreater(plan["entry"], plan["stop"])
        self.assertTrue(all(x > plan["entry"] for x in plan["targets"]))
        self.assertGreaterEqual(plan["reward_risk"][1], 2.0)
        self.assertGreaterEqual(plan["reward_risk"][2], 3.0)

    def test_short_plan_uses_bid_and_valid_directional_levels(self):
        plan = build_trade_plan(self.bars, self.quote, "SHORT", now=self.now)
        self.assertTrue(plan["available"], plan)
        self.assertEqual(plan["entry_basis"], "bid")
        self.assertLess(plan["entry"], plan["stop"])
        self.assertTrue(all(x < plan["entry"] for x in plan["targets"]))
        self.assertGreaterEqual(plan["reward_risk"][1], 2.0)
        self.assertGreaterEqual(plan["reward_risk"][2], 3.0)

    def test_long_targets_use_confirmed_resistance_levels(self):
        bars = [dict(bar) for bar in self.bars]
        bars[20]["high"] = 103.0
        bars[25]["high"] = 105.0
        plan = build_trade_plan(bars, self.quote, "LONG", now=self.now)
        self.assertTrue(plan["available"], plan)
        self.assertEqual(plan["target_method"][:2], [
            "nearest_confirmed_H1_swing", "next_confirmed_H1_swing"
        ])
        self.assertEqual(plan["targets"][:2], [103.0, 105.0])
        self.assertEqual(len(plan["targets"]), 3)
        self.assertGreater(plan["targets"][2], plan["targets"][1])
        self.assertGreaterEqual(plan["reward_risk"][2], 3.0)
        self.assertLess(plan["targets"][0], plan["targets"][1])

    def test_short_targets_use_confirmed_support_levels(self):
        bars = [dict(bar) for bar in self.bars]
        bars[20]["low"] = 97.0
        bars[25]["low"] = 95.0
        plan = build_trade_plan(bars, self.quote, "SHORT", now=self.now)
        self.assertTrue(plan["available"], plan)
        self.assertEqual(plan["target_method"][:2], [
            "nearest_confirmed_H1_swing", "next_confirmed_H1_swing"
        ])
        self.assertEqual(plan["targets"][:2], [97.0, 95.0])
        self.assertEqual(len(plan["targets"]), 3)
        self.assertLess(plan["targets"][2], plan["targets"][1])
        self.assertGreaterEqual(plan["reward_risk"][2], 3.0)
        self.assertGreater(plan["targets"][0], plan["targets"][1])

    def test_stale_quote_fails_closed(self):
        quote = {**self.quote, "observed_at": (self.now - timedelta(minutes=16)).isoformat()}
        plan = build_trade_plan(self.bars, quote, "LONG", now=self.now)
        self.assertFalse(plan["available"])
        self.assertIn("stale", plan["reason"])

    def test_previous_session_h1_bar_allowed_during_early_open_as_context_only(self):
        now = datetime(2026, 12, 9, 4, 0, tzinfo=timezone.utc)  # 07:00 Moscow
        bars = [
            {**bar, "timestamp": (now - timedelta(hours=8 + 30 - i)).isoformat()}
            for i, bar in enumerate(self.bars)
        ]
        quote = {**self.quote, "observed_at": (now - timedelta(minutes=2)).isoformat()}
        plan = build_trade_plan(bars, quote, "LONG", now=now)
        self.assertTrue(plan["available"], plan)
        self.assertEqual(plan["h1_context"], "previous_session_only")
        self.assertFalse(plan["h1_current_session_confirmed"])

    def test_previous_session_h1_bar_does_not_get_grace_later_in_day(self):
        now = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)  # 11:00 Moscow
        bars = [
            {**bar, "timestamp": (now - timedelta(hours=8 + 30 - i)).isoformat()}
            for i, bar in enumerate(self.bars)
        ]
        quote = {**self.quote, "observed_at": (now - timedelta(minutes=2)).isoformat()}
        plan = build_trade_plan(bars, quote, "LONG", now=now)
        self.assertFalse(plan["available"])
        self.assertIn("stale", plan["reason"])

    def test_stale_h1_bars_fail_closed(self):
        bars = [
            {**bar, "timestamp": (self.now - timedelta(hours=8 + 30 - i)).isoformat()}
            for i, bar in enumerate(self.bars)
        ]
        plan = build_trade_plan(bars, self.quote, "LONG", now=self.now)
        self.assertFalse(plan["available"])
        self.assertIn("stale", plan["reason"])

    def test_insufficient_bars_fail_closed(self):
        plan = build_trade_plan(self.bars[:10], self.quote, "LONG", now=self.now)
        self.assertFalse(plan["available"])

    def test_invalid_ohlc_is_not_used_to_make_a_plan(self):
        bars = [dict(bar, high=90.0) for bar in self.bars]
        plan = build_trade_plan(bars, self.quote, "LONG", now=self.now)
        self.assertFalse(plan["available"])

    def test_missing_quote_fails_closed(self):
        plan = build_trade_plan(self.bars, {}, "LONG", now=self.now)
        self.assertFalse(plan["available"])

    def test_invalid_direction_fails_closed(self):
        plan = build_trade_plan(self.bars, self.quote, "FLAT", now=self.now)
        self.assertFalse(plan["available"])


if __name__ == "__main__":
    unittest.main()
