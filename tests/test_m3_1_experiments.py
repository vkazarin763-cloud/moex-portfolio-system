import unittest
from scripts.m3_1_experiments import run_variant
from test_m3_portfolio import make_histories

class M31Tests(unittest.TestCase):
    def test_all_modes_produce_metrics(self):
        histories=make_histories()
        for mode in ("baseline","market_trend","volatility","drawdown_guard"):
            with self.subTest(mode=mode):
                m=run_variant(histories,mode)
                self.assertGreater(m["observations"],0)
                self.assertIn("total_return",m)
                self.assertIn("max_drawdown",m)
                self.assertGreaterEqual(m["average_holdings"],0)
