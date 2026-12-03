import unittest
from scripts.market_pattern_discovery import stats, match

class PatternDiscoveryTests(unittest.TestCase):
    def test_long_cost_is_deducted(self):
        samples = [{"y": 0.02}, {"y": -0.005}]
        result = stats(samples, 1, 10)
        self.assertAlmostEqual(result["mean_net_bps"], 65.0)

    def test_short_direction_is_inverted(self):
        samples = [{"y": -0.02}, {"y": 0.005}]
        result = stats(samples, -1, 10)
        self.assertAlmostEqual(result["mean_net_bps"], 65.0)

    def test_match_uses_feature_threshold(self):
        sample = {"x": {"return_1": -0.03, "range_pct": 0.02}}
        candidate = {"conditions": [("return_1", "low", -0.01), ("range_pct", "high", 0.01)]}
        self.assertTrue(match(sample, candidate))

if __name__ == "__main__":
    unittest.main()
