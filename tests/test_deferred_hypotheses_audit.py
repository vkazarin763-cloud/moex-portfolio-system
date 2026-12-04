import unittest
from scripts.deferred_hypotheses_audit import qtile, stats, split

class DeferredAuditTests(unittest.TestCase):
    def test_quantile_interpolates(self):
        self.assertAlmostEqual(qtile([0,10,20,30],.5),15)
    def test_costs_are_round_trip_subtracted(self):
        self.assertAlmostEqual(stats([{"gross_bps":50}],20)["mean_net_bps"],30)
    def test_period_split_purges_exit_after_boundary(self):
        trades=[{"signal_date":"2025-12-30","exit_date":"2026-01-02"},
                {"signal_date":"2025-12-20","exit_date":"2025-12-25"}]
        self.assertEqual(len(split(trades,"2025-01-01","2025-12-31")),1)

if __name__=="__main__":unittest.main()
