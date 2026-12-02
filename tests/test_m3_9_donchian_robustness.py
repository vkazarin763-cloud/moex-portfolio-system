import unittest
from scripts.m3_9_donchian_robustness import donchian_score, turnover


class M39DonchianRobustnessTests(unittest.TestCase):
    def test_breakout_uses_prior_high_excluding_current_bar(self):
        closes = [100.0 + i for i in range(20)] + [125.0]
        self.assertIsNotNone(donchian_score(closes, 20, 20))
        self.assertIsNone(donchian_score([100.0] * 21, 20, 20))

    def test_period_requires_enough_history(self):
        self.assertIsNone(donchian_score([100.0] * 10, 9, 10))

    def test_turnover_counts_entries_and_exits(self):
        self.assertAlmostEqual(turnover({"B": 0.1}, {"A": 0.1}, ["A", "B"]), 0.2)

    def test_turnover_counts_weight_changes(self):
        self.assertAlmostEqual(turnover({"A": 0.05}, {"A": 0.10}, ["A"]), 0.05)


if __name__ == "__main__":
    unittest.main()
