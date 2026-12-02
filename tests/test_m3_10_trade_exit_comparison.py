import unittest
from scripts.m3_10_trade_exit_comparison import apply_ruble_risk_budget, make_adaptive_plan, make_trade_plan, simulate_variant, summarize, summarize_by_side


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

    def test_atr_variant_does_not_reenter_until_fresh_signal(self):
        bars = make_bars([100] * 50)
        signals = [0] * 50
        for i in range(25, 28):
            signals[i] = 1
        for i in range(30, 45):
            signals[i] = 1
        # First entry is on bar 26; bar 27 crosses its stop.
        bars[27].update({"open": 100, "high": 101, "low": 90, "close": 95})
        # A persistent signal must not trigger a replacement entry at this open.
        bars[28].update({"open": 102, "high": 103, "low": 101, "close": 102})
        # A fresh signal after a flat period may open a new trade at bar 31.
        bars[31].update({"open": 104, "high": 105, "low": 103, "close": 104})
        result = simulate_variant(bars, signals, 25, 49, "atr_1_5x_2R")
        self.assertEqual(len(result["trades"]), 2)
        self.assertEqual(result["trades"][0]["entry"], 100)
        self.assertEqual(result["trades"][0]["exit_reason"], "STOP_LOSS")
        # No replacement entry at 102 while the old signal persists.
        self.assertEqual(result["trades"][1]["entry"], 104)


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

    def test_ruble_risk_budget_sizes_each_trade_and_includes_costs(self):
        trades = [{
            "side": "LONG", "entry": 100.0, "exit": 106.0,
            "risk_per_unit": 2.0, "planned_reward_per_unit": 4.0,
            "net_pnl_per_unit": 5.5,
        }]
        apply_ruble_risk_budget(trades, 1000.0)
        trade = trades[0]
        self.assertAlmostEqual(trade["planned_loss_at_stop_rub_including_costs"], 1000.0, places=2)
        self.assertGreater(trade["theoretical_units"], 0)
        self.assertGreater(trade["position_notional_rub"], 0)
        self.assertGreater(trade["planned_profit_at_target_rub_net_estimate"], 0)
        self.assertAlmostEqual(trade["realized_pnl_rub"], trade["theoretical_units"] * 5.5, places=1)

    def test_fixed_target_grid_uses_requested_r_multiples(self):
        for multiple in (1.0, 1.5, 2.0, 3.0, 5.0):
            plan = make_trade_plan("LONG", 100.0, 2.0, 1.5, multiple)
            self.assertAlmostEqual(plan.risk_reward, multiple)
            self.assertAlmostEqual(plan.reward_per_unit, plan.risk_per_unit * multiple)

    def test_trailing_variant_has_no_fixed_target_and_keeps_initial_risk(self):
        bars = make_bars([100] * 50)
        signals = [0] * 50
        for i in range(25, 45):
            signals[i] = 1
        result = simulate_variant(bars, signals, 25, 49, "atr_1_5x_trailing_2ATR")
        self.assertEqual(len(result["trades"]), 1)
        trade = result["trades"][0]
        self.assertIsNone(trade["target_price"])
        self.assertIsNone(trade["planned_reward_per_unit"])
        self.assertIsNone(trade["planned_rr"])
        self.assertGreater(trade["risk_per_unit"], 0)
        self.assertTrue(trade["entry_date"])
        self.assertTrue(trade["exit_date"])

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
