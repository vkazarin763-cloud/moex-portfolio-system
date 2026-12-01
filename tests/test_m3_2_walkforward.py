import unittest
from scripts.m3_2_walkforward import evaluate
from test_m3_portfolio import make_histories

class M32Tests(unittest.TestCase):
    def test_baseline_and_filters_return_metrics(self):
        histories=make_histories()
        for lookback in (0,50,100):
            with self.subTest(lookback=lookback):
                metrics,returns,turnover,holdings=evaluate(histories,100,180,lookback)
                self.assertGreater(metrics["observations"],0)
                self.assertEqual(len(returns),len(turnover))
                self.assertEqual(len(returns),len(holdings))
                self.assertIn("total_return",metrics)
