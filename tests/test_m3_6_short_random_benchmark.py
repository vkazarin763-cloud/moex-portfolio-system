import unittest
from scripts.m3_6_short_random_benchmark import matched_random_path, turnover_between


class M36ShortRandomBenchmarkTests(unittest.TestCase):
    def test_random_path_matches_holdings_and_short_exposure(self):
        strategy = [{"A": -0.1, "B": -0.1}, {"B": -0.1, "C": -0.1}, {}]
        targets, _, _ = matched_random_path(strategy, ["A", "B", "C", "D", "E"], __import__("random").Random(7))
        for expected, actual in zip(strategy, targets):
            self.assertEqual(len(expected), len(actual))
            self.assertAlmostEqual(sum(-w for w in expected.values()), sum(-w for w in actual.values()))
            self.assertTrue(all(weight < 0 for weight in actual.values()))

    def test_turnover_function_counts_entry_and_exit(self):
        self.assertAlmostEqual(turnover_between({"B": -0.1}, {"A": -0.1}), 0.2)

    def test_retention_matches_feasible_strategy_turnover(self):
        import random
        strategy = [{"A": -0.1, "B": -0.1}, {"B": -0.1, "C": -0.1}, {}]
        targets, mean_error, close_share = matched_random_path(
            strategy, ["A", "B", "C", "D", "E"], random.Random(7)
        )
        self.assertAlmostEqual(mean_error, 0.0)
        self.assertEqual(close_share, 1.0)
        self.assertEqual(len(targets[0]), 2)
        self.assertEqual(len(targets[1]), 2)
        self.assertEqual(targets[2], {})

    def test_random_selection_is_reproducible(self):
        import random
        strategy = [{"A": -0.1, "B": -0.1}, {"B": -0.1, "C": -0.1}]
        a = matched_random_path(strategy, ["A", "B", "C", "D"], random.Random(42))[0]
        b = matched_random_path(strategy, ["A", "B", "C", "D"], random.Random(42))[0]
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
