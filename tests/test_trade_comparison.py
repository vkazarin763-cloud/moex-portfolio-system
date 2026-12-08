import unittest
from datetime import datetime, timedelta, timezone

from signal_hub.trade_comparison import simulate_exit_comparison


class FixedVsAdaptiveComparisonTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
        self.opened_at = (self.now - timedelta(hours=30)).isoformat()
        self.bars = [
            {
                "timestamp": (self.now - timedelta(hours=30 - i)).isoformat(),
                "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0,
            }
            for i in range(30)
        ]
        self.plan = {
            "available": True, "direction": "LONG", "entry": 100.0,
            "stop": 97.0, "targets": [104.5, 106.0],
        }

    def test_fixed_and_adaptive_use_same_closed_h1_data(self):
        bars = [dict(bar) for bar in self.bars]
        bars[-1].update({"high": 107.0, "low": 99.0, "close": 106.5})
        result = simulate_exit_comparison(
            self.plan, bars, self.opened_at, now=self.now,
        )
        self.assertTrue(result["available"], result)
        self.assertEqual(result["bars_used"], 30)
        self.assertEqual(result["baseline"]["status"], "closed")
        self.assertEqual(result["adaptive"]["status"], "closed")
        self.assertAlmostEqual(result["baseline"]["realized_or_mark_r"], 1.75)
        self.assertAlmostEqual(result["adaptive"]["realized_or_mark_r"], 2.0)
        self.assertAlmostEqual(result["difference_r"], 0.25)

    def test_stop_has_priority_when_same_candle_hits_stop_and_target(self):
        bars = [dict(bar) for bar in self.bars]
        bars[-1].update({"high": 107.0, "low": 96.0, "close": 100.0})
        result = simulate_exit_comparison(
            self.plan, bars, self.opened_at, now=self.now,
        )
        self.assertEqual(result["baseline"]["exit_reason"], "stop_loss")
        self.assertIn(result["adaptive"]["exit_reason"], {"initial_stop", "adaptive_trailing_stop"})
        self.assertAlmostEqual(result["baseline"]["realized_or_mark_r"], -1.0)
        self.assertAlmostEqual(result["adaptive"]["realized_or_mark_r"], -1.0)

    def test_adaptive_can_extend_target_beyond_two_r(self):
        bars = [dict(bar) for bar in self.bars]
        pivot_index = 25
        bars[pivot_index].update({"high": 108.0, "low": 99.0, "close": 100.0})
        bars[-1].update({"high": 107.0, "low": 99.0, "close": 106.5})
        result = simulate_exit_comparison(
            self.plan, bars, self.opened_at, now=self.now,
        )
        self.assertTrue(result["available"], result)
        self.assertEqual(result["baseline"]["status"], "closed")
        self.assertEqual(result["adaptive"]["status"], "open")
        self.assertGreater(result["adaptive"]["current_target"], 106.0)

    def test_invalid_plan_fails_closed(self):
        result = simulate_exit_comparison(
            {**self.plan, "stop": 101.0}, self.bars, self.opened_at, now=self.now,
        )
        self.assertFalse(result["available"])


if __name__ == "__main__":
    unittest.main()
