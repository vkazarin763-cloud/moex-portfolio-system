import unittest
from scripts.m3_3_adaptive import evaluate, exposure_for_breadth
from test_m3_portfolio import make_histories

class M33Tests(unittest.TestCase):
    def test_exposure_bands_are_predeclared(self):
        self.assertEqual(exposure_for_breadth(0.20), 0.25)
        self.assertEqual(exposure_for_breadth(0.40), 0.60)
        self.assertEqual(exposure_for_breadth(0.54), 0.60)
        self.assertEqual(exposure_for_breadth(0.55), 1.00)
        self.assertEqual(exposure_for_breadth(None), 0.25)

    def test_variants_return_aligned_metrics(self):
        histories = make_histories()
        for mode in ("baseline", "breadth_55", "breadth_volatility", "graduated_cash"):
            with self.subTest(mode=mode):
                metrics, returns, turnover, holdings = evaluate(histories, 100, 180, mode)
                self.assertGreater(metrics["observations"], 0)
                self.assertEqual(len(returns), len(turnover))
                self.assertEqual(len(returns), len(holdings))
                self.assertIn("total_return", metrics)
                self.assertGreaterEqual(metrics["average_gross_exposure"], 0)
