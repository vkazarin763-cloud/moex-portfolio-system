import unittest
from scripts.m3_4_random_benchmark import random_targets, percentile, run_experiment
from test_m3_portfolio import make_histories
import random

class M34Tests(unittest.TestCase):
    def test_random_targets_match_count_and_exposure(self):
        rows = [("d1","d2",{"AAA":0.1,"BBB":0.1}), ("d2","d3",{})]
        targets = random_targets(rows, ["AAA","BBB","CCC","DDD"], random.Random(7))
        self.assertEqual(len(targets[0]), 2)
        self.assertAlmostEqual(sum(targets[0].values()), 0.2)
        self.assertEqual(targets[1], {})
        self.assertTrue(all(w <= 0.1 for w in targets[0].values()))

    def test_percentile_interpolation(self):
        self.assertEqual(percentile([0,10],0.5), 5.0)

    def test_experiment_is_reproducible_and_reports_all_modes(self):
        h = make_histories()
        a = run_experiment(h, runs=5, seed=123)
        b = run_experiment(h, runs=5, seed=123)
        self.assertEqual(a["aggregate_oos"], b["aggregate_oos"])
        self.assertEqual(set(a["aggregate_oos"]), {"baseline","breadth_55","breadth_volatility"})

if __name__ == "__main__":
    unittest.main()
