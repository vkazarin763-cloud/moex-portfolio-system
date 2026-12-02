import unittest
from scripts.per_trade_risk_reward import (
    atr, make_levels, simulate_trade, estimate_win_probability, expected_value_r
)


def bar(o, h, l, c):
    return {"open": o, "high": h, "low": l, "close": c}


class PerTradeRiskRewardTests(unittest.TestCase):
    def test_long_and_short_levels_are_directional(self):
        self.assertEqual(make_levels(100, 1, 2), (96, 108))
        self.assertEqual(make_levels(100, -1, 2), (104, 92))

    def test_atr_uses_only_available_history(self):
        bars = [bar(10, 12, 9, 11), bar(11, 13, 10, 12)]
        self.assertEqual(atr(bars, 2), 3.0)

    def test_stop_wins_when_both_levels_touched(self):
        bars = [bar(100, 101, 99, 100), bar(100, 109, 95, 102)]
        result = simulate_trade(bars, 0, 1, 96, 108, cost_bps_per_side=0)
        self.assertEqual(result.exit_reason, "stop_and_target_same_bar_stop_first")
        self.assertEqual(result.exit_price, 96)

    def test_gap_through_stop_gets_worse_open_fill(self):
        bars = [bar(100, 101, 99, 100), bar(90, 95, 88, 92)]
        result = simulate_trade(bars, 0, 1, 96, 108, cost_bps_per_side=0)
        self.assertEqual(result.exit_reason, "stop_gap")
        self.assertEqual(result.exit_price, 90)

    def test_take_profit_and_time_exit(self):
        bars = [bar(100, 101, 99, 100), bar(101, 105, 100, 104),
                bar(104, 109, 103, 108)]
        self.assertEqual(simulate_trade(bars, 0, 1, 96, 108).exit_reason, "take_profit")
        self.assertEqual(simulate_trade(bars, 0, 1, 96, 120, max_bars=1).exit_reason, "time_exit")

    def test_short_stop_and_target(self):
        bars = [bar(100, 101, 99, 100), bar(100, 105, 90, 99)]
        result = simulate_trade(bars, 0, -1, 104, 92, cost_bps_per_side=0)
        self.assertEqual(result.exit_reason, "stop_and_target_same_bar_stop_first")

    def test_probability_uses_only_prior_sample_and_flags_small_n(self):
        result = estimate_win_probability([True, False, True], min_samples=30)
        self.assertEqual(result["status"], "INSUFFICIENT_HISTORY")
        self.assertEqual(result["samples"], 3)
        self.assertAlmostEqual(result["probability"], 3/5)

    def test_expected_value_in_r_units(self):
        self.assertAlmostEqual(expected_value_r(0.6, 2, 1, 0.1), 0.7)


if __name__ == "__main__":
    unittest.main()
