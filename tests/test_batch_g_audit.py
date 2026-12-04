import unittest
from scripts.batch_g_audit import qtile,period,true_range

class BatchGTests(unittest.TestCase):
    def test_quantile_interpolation(self):
        self.assertAlmostEqual(qtile([0,10],.5),5.0)
    def test_split_boundaries(self):
        self.assertEqual(period("2024-12-31"),"train")
        self.assertEqual(period("2025-01-01"),"validation_2025")
        self.assertEqual(period("2026-01-01"),"test_2026_partial")
    def test_true_range(self):
        self.assertEqual(true_range({"high":12,"low":9},10),3)
        self.assertEqual(true_range({"high":12,"low":9},14),5)
if __name__=="__main__":unittest.main()

# Re-run after tightening G05 cumulative-recovery eligibility.

# Re-run after correcting G05 syntax.

# Trigger artifact path correction verification.
