import unittest
from datetime import datetime, timedelta, timezone

from signal_hub.trade_management import evaluate_hourly_management


class HourlyTradeManagementTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
        self.bars = [
            {
                "timestamp": (self.now - timedelta(hours=30 - i)).isoformat(),
                "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0,
            }
            for i in range(30)
        ]
        self.plan = {
            "available": True, "direction": "LONG", "entry": 100.0,
            "initial_stop": 97.0, "current_stop": 97.0,
            "targets": [104.5, 106.0],
        }

    def test_tightens_stop_to_confirmed_recent_structure(self):
        result = evaluate_hourly_management(self.plan, self.bars, now=self.now)
        self.assertTrue(result["available"], result)
        self.assertEqual(result["action"], "TIGHTEN_STOP")
        self.assertEqual(result["initial_stop"], 97.0)
        self.assertGreater(result["proposed_stop"], result["current_stop"])

    def test_stop_breach_is_detected_only_on_closed_hourly_candle(self):
        bars = [dict(bar) for bar in self.bars]
        bars[-1]["low"] = 96.0
        bars[-1]["close"] = 96.5
        result = evaluate_hourly_management(self.plan, bars, now=self.now)
        self.assertEqual(result["action"], "EXIT_REVIEW")
        self.assertIn("closed H1", result["reason"])

    def test_trailing_stop_never_moves_away_from_profit(self):
        bars = [dict(bar) for bar in self.bars]
        bars[-1]["low"] = 99.5
        result = evaluate_hourly_management(self.plan, bars, now=self.now)
        self.assertGreaterEqual(result["proposed_stop"], self.plan["current_stop"])

    def test_stale_hourly_data_fails_closed(self):
        bars = [
            {**bar, "timestamp": (self.now - timedelta(hours=8 + 30 - i)).isoformat()}
            for i, bar in enumerate(self.bars)
        ]
        result = evaluate_hourly_management(self.plan, bars, now=self.now)
        self.assertFalse(result["available"])
        self.assertEqual(result["action"], "NO_UPDATE")

    def test_invalid_plan_fails_closed(self):
        result = evaluate_hourly_management({**self.plan, "initial_stop": 101.0},
                                             self.bars, now=self.now)
        self.assertFalse(result["available"])
        self.assertEqual(result["action"], "NO_UPDATE")


if __name__ == "__main__":
    unittest.main()
