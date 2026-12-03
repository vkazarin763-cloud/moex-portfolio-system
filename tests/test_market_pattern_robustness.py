import unittest
from scripts.market_pattern_robustness import grouped_stats, evaluate_frozen

class RobustnessTests(unittest.TestCase):
    def test_cost_stress_reduces_expectancy(self):
        samples = [{"y": 0.02}, {"y": -0.005}]
        result = grouped_stats(samples, 1, (10.0, 20.0, 30.0))
        self.assertGreater(result["10"]["mean_net_bps"], result["20"]["mean_net_bps"])
        self.assertGreater(result["20"]["mean_net_bps"], result["30"]["mean_net_bps"])

    def test_grouping_by_symbol_and_year(self):
        candidate = {"direction_value": 1, "conditions": []}
        samples = [
            {"symbol": "AAA", "sample_date": "2026-01-05", "y": 0.01, "x": {}},
            {"symbol": "BBB", "sample_date": "2026-02-05", "y": -0.01, "x": {}},
        ]
        result = evaluate_frozen(candidate, samples)
        self.assertEqual(result["test_instruments_count"], 2)
        self.assertEqual(result["test_years_count"], 1)
        self.assertEqual(result["test_overall"]["10"]["n"], 2)

if __name__ == "__main__":
    unittest.main()
