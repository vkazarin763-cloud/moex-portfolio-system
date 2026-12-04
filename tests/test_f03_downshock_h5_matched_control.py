import unittest
from scripts.f03_downshock_h5_matched_control import distance, FEATURES, qtile, period_for

class F03MatchedControlTests(unittest.TestCase):
    def test_distance_zero_for_identical_features(self):
        a={k:1.0 for k in FEATURES}
        self.assertEqual(distance(a,a,{k:1.0 for k in FEATURES}),0.0)
    def test_distance_symmetric(self):
        a={k:0.0 for k in FEATURES}; b={k:1.0 for k in FEATURES}
        s={k:2.0 for k in FEATURES}
        self.assertAlmostEqual(distance(a,b,s),distance(b,a,s))
    def test_quantile_interpolates(self):
        self.assertAlmostEqual(qtile([0,10],.5),5.0)
    def test_period_split(self):
        self.assertEqual(period_for("2025-06-01"),"validation_2025")
        self.assertEqual(period_for("2026-01-01"),"test_2026_partial")
    def test_control_features_include_event_specific_dimensions(self):
        self.assertIn("semivar_ratio",FEATURES)
        self.assertIn("daily_return",FEATURES)
if __name__=="__main__": unittest.main()
