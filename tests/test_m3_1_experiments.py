import unittest
from scripts.m3_1_experiments import run_variant
from scripts.test_m3_portfolio import make_histories

class M31Tests(unittest.TestCase):
    def test_variant_returns_metrics(self):
        for mode in ("baseline","market_trend","volatility","drawdown_guard"):
            m=run_variant(make_histories(),mode)
            self.assertIn("total_return",m)
            self.assertIn("max_drawdown",m)
            self.assertEqual(m["observations"],599)
