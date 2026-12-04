import unittest
from scripts.e07_h5_matched_control_audit import fit_scales, distance, matched_pairs

class E07MatchedTests(unittest.TestCase):
    def test_scales_fit_training_only(self):
        f={"2024-01-01":{"market_vol20":1.0,"market_return20":0.0,"current_dispersion":2.0},
           "2024-01-02":{"market_vol20":3.0,"market_return20":2.0,"current_dispersion":4.0},
           "2025-01-01":{"market_vol20":100.0,"market_return20":100.0,"current_dispersion":100.0}}
        s=fit_scales(f,list(f))
        self.assertEqual(s["market_vol20"]["median"],2.0)
    def test_nearest_match_same_period_and_no_reuse(self):
        f={
          "2025-01-01":{"market_vol20":1.0,"market_return20":0.0,"current_dispersion":2.0},
          "2025-01-02":{"market_vol20":1.1,"market_return20":0.1,"current_dispersion":2.1},
          "2025-01-03":{"market_vol20":1.2,"market_return20":0.2,"current_dispersion":2.2},
          "2024-01-01":{"market_vol20":1.0,"market_return20":0.0,"current_dispersion":2.0}}
        scales={k:{"scale":1.0} for k in ("market_vol20","market_return20","current_dispersion")}
        outcomes={d:{"gross_paired_return":r} for d,r in [
          ("2025-01-01",.01),("2025-01-02",.02),("2025-01-03",.03),("2024-01-01",.04)]}
        pairs=matched_pairs(["2025-01-01"],["2025-01-02","2024-01-01","2025-01-03"],f,scales,outcomes,set(),{d:i for i,d in enumerate(sorted(f))})
        self.assertEqual(len(pairs),1)
        self.assertIn(pairs[0]["control_date"],("2025-01-02","2025-01-03"))
    def test_distance_zero_for_identical_features(self):
        x={"market_vol20":1.0,"market_return20":2.0,"current_dispersion":3.0}
        s={k:{"scale":1.0} for k in x}
        self.assertEqual(distance(x,x,s),0.0)

if __name__=="__main__": unittest.main()
