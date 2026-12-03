import unittest
from scripts.price_prediction_cross_sectional import add_cross_sectional_features, percentile_rank

class CrossSectionalFeatureTests(unittest.TestCase):
    def test_percentile_rank_handles_ties(self):
        self.assertAlmostEqual(percentile_rank(2.0, [1.0, 2.0, 2.0, 3.0]), 0.5)

    def test_same_date_features_are_shared_and_ranks_differ(self):
        samples = [
            {"symbol":"A", "sample_date":"2025-01-02", "x":{"return_1":0.01,"return_5":0.02,"return_20":0.03}},
            {"symbol":"B", "sample_date":"2025-01-02", "x":{"return_1":-0.01,"return_5":0.00,"return_20":0.01}},
        ]
        out = add_cross_sectional_features(samples)
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(out[0]["x"]["market_breadth_positive_1"], 0.5)
        self.assertAlmostEqual(out[1]["x"]["market_breadth_positive_1"], 0.5)
        self.assertNotEqual(out[0]["x"]["cs_rank_return_1"], out[1]["x"]["cs_rank_return_1"])
        self.assertEqual(out[0]["x"]["cross_section_instruments"], 2.0)

if __name__ == "__main__":
    unittest.main()
