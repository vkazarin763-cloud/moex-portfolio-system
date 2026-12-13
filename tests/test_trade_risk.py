import unittest
from scripts.trade_risk import calculate_atr, evaluate_trade_outcome, make_trade_plan, resolve_exit, size_by_risk

class TradeRiskTests(unittest.TestCase):
    def test_long_plan_and_rr(self):
        p = make_trade_plan("LONG", 100, 2, 1.5, 2)
        self.assertEqual((p.stop, p.target, p.risk_reward), (97, 106, 2))
    def test_short_plan(self):
        p = make_trade_plan("SHORT", 100, 2, 1.5, 2)
        self.assertEqual((p.stop, p.target, p.risk_reward), (103, 94, 2))
    def test_invalid_inputs(self):
        with self.assertRaises(ValueError): make_trade_plan("LONG", 100, 0)
        with self.assertRaises(ValueError): make_trade_plan("BUY", 100, 2)
    def test_atr_uses_completed_bars(self):
        bars = [{"high":11,"low":9,"close":10},{"high":13,"low":10,"close":12},{"high":14,"low":11,"close":13}]
        self.assertEqual(calculate_atr(bars, 2), 3)
    def test_risk_budget(self):
        r = size_by_risk(100, 97, 300)
        self.assertEqual(r["units"], 100)
        self.assertEqual(r["planned_loss_at_stop"], 300)
    def test_stop_first_when_both_hit(self):
        p = make_trade_plan("LONG", 100, 2, 1.5, 2)
        r = resolve_exit(p, {"open":100,"high":107,"low":96,"close":102})
        self.assertEqual((r.exit_reason, r.exit_price), ("STOP_LOSS", 97))
    def test_long_stop_gap(self):
        p = make_trade_plan("LONG", 100, 2, 1.5, 2)
        r = resolve_exit(p, {"open":95,"high":99,"low":94,"close":96})
        self.assertEqual(r.exit_price, 95)
    def test_short_stop_gap(self):
        p = make_trade_plan("SHORT", 100, 2, 1.5, 2)
        r = resolve_exit(p, {"open":105,"high":106,"low":101,"close":104})
        self.assertEqual(r.exit_price, 105)
    def test_costs_reduce_profit(self):
        p = make_trade_plan("LONG", 100, 2, 1.5, 2)
        r = resolve_exit(p, {"open":100,"high":107,"low":99,"close":106}, 20)
        self.assertEqual(r.exit_reason, "TAKE_PROFIT")
        self.assertLess(r.net_pnl_per_unit, r.gross_pnl_per_unit)
        self.assertLess(r.realized_r, 2)
    def test_time_exit(self):
        p = make_trade_plan("SHORT", 100, 2, 1.5, 2)
        r = evaluate_trade_outcome(p, [{"open":100,"high":101,"low":99,"close":99.5}])
        self.assertEqual(r.exit_reason, "TIME_EXIT")

if __name__ == "__main__":
    unittest.main()
