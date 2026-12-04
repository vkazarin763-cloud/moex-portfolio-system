import unittest
from scripts.batch_f_audit import qtile, trade_stats, period_trades

class BatchFTests(unittest.TestCase):
    def test_quantile_interpolation(self):
        self.assertAlmostEqual(qtile([0,10,20,30],.5),15)
    def test_cost_deduction(self):
        self.assertEqual(trade_stats([{"gross_bps":50}],20)["mean_net_bps"],30)
    def test_period_purges_cross_boundary(self):
        ts=[{"signal_date":"2025-12-30","exit_date":"2026-01-02"},{"signal_date":"2025-12-20","exit_date":"2025-12-25"}]
        self.assertEqual(len(period_trades(ts,"2025-01-01","2025-12-31")),1)

if __name__=="__main__":unittest.main()

# Re-run after fixing Batch F event-generation indentation.

# Re-run after wiring F02 unconditional correlation series.

# Re-run after returning F02 correlation series from generator.

# Re-run after adding train-period diagnostics and purged F02 controls.
