import unittest
from scripts.m3_10_trade_exit_comparison import make_adaptive_plan, simulate_variant, summarize, summarize_by_side


def make_bars(closes):
    return [{"date": f"2025-01-{i+1:02d}", "open": float(c), "high": float(c)+1,
             "low": float(c)-1, "close": float(c), "volume": 1000} for i, c in enumerate(closes)]


class M310TradeExitTests(unittest.TestCase):
    def test_adaptive_long_stop_beyond_swing(self):
        bars = [{"high": 102, "low": 99, "close": 100} for _ in range(10)]
        bars[-1]["low"] = 95
        plan = make_adaptive_plan("LONG", 100, 2, bars)
        self.assertLess(plan.stop, 95)
        self.assertAlmostEqual(plan.risk_reward, 2)

    def test_adaptive_short_stop_beyond_swing(self):
        bars = [{"high": 101, "low": 98, "close": 100} for _ in range(10)]
        bars[-1]["high"] = 105
        plan = make_adaptive_plan("SHORT", 100, 2, bars)
        self.assertGreater(plan.stop, 105)
        self.assertAlmostEqual(plan.risk_reward, 2)

    def test_baseline_ignores_intraday_barriers(self):
        bars = make_bars([100] * 40)
        bars[25].update({"high": 110, "low": 90})
        signals = [0] * 40
        for i in range(15, 25):
            signals[i] = 1
        result = simulate_variant(bars, signals, 15, 35, "baseline_signal_exit")
        self.assertEqual(len(result["trades"]), 1)
        self.assertEqual(result["trades"][0]["exit_reason"], "SIGNAL_EXIT")

    def test_atr_variant_respects_stop_hit(self):
        bars = make_bars([100] * 50)
        signals = [0] * 50
        for i in range(25, 45):
            signals[i] = 1
        # The entry is on bar 26; a later bar crosses the stop.
        bars[27].update({"open": 100, "high": 101, "low": 90, "close": 95})
        bars[28].update({"open": 102, "high": 103, "low": 101, "close": 102})
        result = simulate_variant(bars, signals, 25, 49, "atr_1_5x_2R")
        stopped = [t for t in result["trades"] if t["exit_reason"] == "STOP_LOSS"]
        self.assertTrue(stopped)
        # Re-entry can only happen at the next session's open, not retroactively.
        self.assertEqual(result["trades"][1]["entry"], 102)


    def test_baseline_does_not_skip_trade_if_hypothetical_short_target_is_nonpositive(self):
        bars = [{"date": f"2025-02-{i+1:02d}", "open": 5.0, "high": 10.0,
                 "low": 1.0, "close": 5.0, "volume": 1000} for i in range(40)]
        signals = [0] * 40
        for i in range(15, 20):
            signals[i] = -1
        result = simulate_variant(bars, signals, 15, 25, "baseline_signal_exit")
        self.assertEqual(len(result["trades"]), 1)
        self.assertEqual(result["trades"][0]["side"], "SHORT")

    def test_summary_reports_long_and_short_separately(self):
        trades = [
            {"side": "LONG", "net_return_pct": 2.0, "realized_r": 1.0, "exit_reason": "TAKE_PROFIT"},
            {"side": "SHORT", "net_return_pct": -1.0, "realized_r": -0.5, "exit_reason": "STOP_LOSS"},
        ]
        result = summarize_by_side(trades)
        self.assertEqual(result["LONG"]["trade_count"], 1)
        self.assertEqual(result["LONG"]["expectancy_pct"], 2.0)
        self.assertEqual(result["SHORT"]["trade_count"], 1)
        self.assertEqual(result["SHORT"]["expectancy_pct"], -1.0)

    def test_summary_empty(self):
        self.assertEqual(summarize([])["trade_count"], 0)

    def test_summary_win_rate_and_expectancy(self):
        trades = [{"net_return_pct": 2.0, "realized_r": 1.5, "exit_reason": "TAKE_PROFIT"},
                  {"net_return_pct": -1.0, "realized_r": -0.8, "exit_reason": "STOP_LOSS"}]
        result = summarize(trades)
        self.assertEqual(result["win_rate_pct"], 50)
        self.assertEqual(result["expectancy_pct"], 0.5)
        self.assertEqual(result["median_net_return_pct"], 0.5)
        self.assertEqual(result["exit_reasons"]["STOP_LOSS"], 1)


if __name__ == "__main__":
    unittest.main()
