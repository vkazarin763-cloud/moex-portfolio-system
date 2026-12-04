import unittest
from scripts.e08_h5_matched_control import distance, FEATURES, scales

class E08MatchedControlTests(unittest.TestCase):
    def test_distance_zero_for_identical_features(self):
        a={k:1.0 for k in FEATURES}
        self.assertEqual(distance(a,a,{k:1.0 for k in FEATURES}),0.0)
    def test_distance_is_symmetric(self):
        a={k:0.0 for k in FEATURES}; b={k:1.0 for k in FEATURES}
        s={k:2.0 for k in FEATURES}
        self.assertAlmostEqual(distance(a,b,s),distance(b,a,s))
    def test_feature_scales_use_training_only(self):
        rows={"X":[
            {"signal_date":"2024-01-01",**{k:1.0 for k in FEATURES}},
            {"signal_date":"2024-02-01",**{k:3.0 for k in FEATURES}},
            {"signal_date":"2026-01-01",**{k:1000.0 for k in FEATURES}}]}
        scale,n=scales(rows)
        self.assertEqual(n,2)
        self.assertAlmostEqual(scale["cum3"],1.0)
if __name__=="__main__": unittest.main()
