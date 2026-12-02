import random
import unittest
from scripts.m3_8_fair_random_benchmark import matched_random_path, turnover_between


class M38FairRandomBenchmarkTests(unittest.TestCase):
    def test_random_path_matches_daily_holdings_and_exposure(self):
        strategy = [
            {"A": 0.1, "B": 0.1},
            {"B": 0.1, "C": 0.1},
            {},
            {"A": 0.05, "D": 0.05, "E": 0.05},
        ]
        targets, _, _ = matched_random_path(
            strategy, ["A", "B", "C", "D", "E", "F"], random.Random(7)
        )
        for expected, actual in zip(strategy, targets):
            self.assertEqual(len(expected), len(actual))
            self.assertAlmostEqual(sum(expected.values()), sum(actual.values()))
            self.assertTrue(all(weight > 0 for weight in actual.values()))

    def test_turnover_counts_entries_and_exits(self):
        self.assertAlmostEqual(turnover_between({"B": 0.1}, {"A": 0.1}), 0.2)

    def test_feasible_turnover_is_matched(self):
        strategy = [
            {"A": 0.1, "B": 0.1},
            {"B": 0.1, "C": 0.1},
            {},
        ]
        targets, mean_error, close_share = matched_random_path(
            strategy, ["A", "B", "C", "D", "E"], random.Random(7)
        )
        self.assertAlmostEqual(mean_error, 0.0)
        self.assertEqual(close_share, 1.0)
        self.assertEqual([len(x) for x in targets], [2, 2, 0])

    def test_random_path_is_reproducible(self):
        strategy = [{"A": 0.1, "B": 0.1}, {"B": 0.1, "C": 0.1}]
        a = matched_random_path(strategy, ["A", "B", "C", "D"], random.Random(42))[0]
        b = matched_random_path(strategy, ["A", "B", "C", "D"], random.Random(42))[0]
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
