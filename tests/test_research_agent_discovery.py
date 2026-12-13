import unittest
from datetime import datetime, timedelta, timezone

from research_agents.discovery import _daily_trigger, _trade_plan_from_quote


class DiscoveryTriggerTests(unittest.TestCase):
    def test_daily_breakout_generates_long_trigger(self):
        bars = []
        for i in range(25):
            close = 100 + i * 0.1
            bars.append({"open": close - .1, "high": close + .2,
                         "low": close - .2, "close": close})
        bars[-1].update({"close": 104, "high": 104.2})
        result = _daily_trigger(bars)
        self.assertEqual(result["direction"], "LONG")
        self.assertEqual(result["trigger"], "D1_20_BAR_BREAKOUT")

    def test_daily_breakdown_generates_short_trigger(self):
        bars = []
        for i in range(25):
            close = 100 - i * .1
            bars.append({"open": close + .1, "high": close + .2,
                         "low": close - .2, "close": close})
        bars[-1].update({"close": 96, "low": 95.8})
        result = _daily_trigger(bars)
        self.assertEqual(result["direction"], "SHORT")
        self.assertEqual(result["trigger"], "D1_20_BAR_BREAKDOWN")

    def test_insufficient_daily_history_has_no_trigger(self):
        self.assertIsNone(_daily_trigger([]))
        self.assertIsNone(_daily_trigger([{"close": 1, "high": 1, "low": 1}] * 21))


class ShadowTradePlanTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        self.bars = []
        for i in range(30):
            stamp = self.now - timedelta(hours=30 - i)
            self.bars.append({
                "timestamp": stamp.isoformat(),
                "open": 100.5, "high": 102.0, "low": 100.0, "close": 101.0,
            })

    def test_long_plan_uses_ask_entry_atr_stop_and_three_targets(self):
        quote = {
            "observed_at": (self.now - timedelta(minutes=1)).isoformat(),
            "bid": 101.0, "ask": 101.2, "price": 101.1,
        }
        plan = _trade_plan_from_quote(self.bars, quote, "LONG", now=self.now)
        self.assertTrue(plan["available"])
        self.assertEqual(plan["entry"], 101.2)
        self.assertLess(plan["stop"], plan["entry"])
        self.assertEqual(plan["reward_risk"], [1.5, 2.5, 3.0])
        self.assertEqual(len(plan["targets"]), 3)
        self.assertTrue(plan["targets"][0] < plan["targets"][1] < plan["targets"][2])
        self.assertEqual(plan["approval"], "not_ai_reviewed")

    def test_short_plan_uses_bid_entry_and_descending_targets(self):
        quote = {
            "observed_at": (self.now - timedelta(minutes=1)).isoformat(),
            "bid": 100.8, "ask": 101.0, "price": 100.9,
        }
        plan = _trade_plan_from_quote(self.bars, quote, "SHORT", now=self.now)
        self.assertTrue(plan["available"])
        self.assertEqual(plan["entry"], 100.8)
        self.assertGreater(plan["stop"], plan["entry"])
        self.assertTrue(plan["targets"][0] > plan["targets"][1] > plan["targets"][2])

    def test_stale_quote_fails_closed(self):
        quote = {
            "observed_at": (self.now - timedelta(minutes=16)).isoformat(),
            "bid": 101.0, "ask": 101.2,
        }
        plan = _trade_plan_from_quote(self.bars, quote, "LONG", now=self.now)
        self.assertFalse(plan["available"])
        self.assertEqual(plan["reason"], "stale_or_future_quote")

    def test_missing_two_sided_quote_fails_closed(self):
        quote = {"observed_at": self.now.isoformat(), "price": 101.0}
        plan = _trade_plan_from_quote(self.bars, quote, "LONG", now=self.now)
        self.assertFalse(plan["available"])
        self.assertEqual(plan["reason"], "quote_missing_bid_ask_or_timestamp")


if __name__ == "__main__":
    unittest.main()
