import random
import unittest

from scripts.m3_4_1_adaptive_fair_benchmark import (
    matched_random_path, turnover_between,
)


class AdaptiveFairBenchmarkTests(unittest.TestCase):
    def test_random_path_matches_holdings_and_gross_exposure(self):
        strategy = [
            {"A": 0.10, "B": 0.10},
            {"A": 0.10, "C": 0.10},
            {},
            {"B": 0.05, "D": 0.05},
        ]
        random_path, _, _ = matched_random_path(
            strategy, ["A", "B", "C", "D", "E"], random.Random(7)
        )
        for expected, actual in zip(strategy, random_path):
            self.assertEqual(len(expected), len(actual))
            self.assertAlmostEqual(sum(expected.values()), sum(actual.values()), places=10)

    def test_turnover_matching_is_closest_feasible(self):
        strategy = [
            {"A": 0.10, "B": 0.10},
            {"A": 0.10, "C": 0.10},
        ]
        random_path, mean_error, _ = matched_random_path(
            strategy, ["A", "B", "C", "D"], random.Random(11)
        )
        desired = turnover_between(strategy[1], strategy[0])
        actual = turnover_between(random_path[1], random_path[0])
        self.assertAlmostEqual(desired, 0.20, places=10)
        self.assertAlmostEqual(actual, desired, places=10)
        self.assertAlmostEqual(mean_error, 0.0, places=10)
        # An exited old name must not re-enter on the same transition.
        self.assertEqual(len(set(random_path[0]) & set(random_path[1])), 1)

    def test_random_path_is_reproducible(self):
        strategy = [{"A": 0.1, "B": 0.1}, {"B": 0.1, "C": 0.1}]
        a, _, _ = matched_random_path(strategy, ["A", "B", "C", "D"], random.Random(123))
        b, _, _ = matched_random_path(strategy, ["A", "B", "C", "D"], random.Random(123))
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
