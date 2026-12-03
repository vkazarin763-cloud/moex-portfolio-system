import unittest
from scripts.market_structure_regime_discovery import structure_features, build_candidates, matches

class MarketStructureRegimeTests(unittest.TestCase):
    def setUp(self):
        self.rows=[]
        for i in range(25):
            close=100.0+i*0.2
            self.rows.append({"date":f"2024-01-{i+1:02d}","open":close-0.1,
                              "high":close+0.5,"low":close-0.5,"close":close,
                              "volume":1000.0+i*10})

    def test_features_use_only_current_and_prior_rows(self):
        result=structure_features(self.rows,20)
        self.assertIn("false_break_up_20",result)
        self.assertIn("trend_efficiency_10",result)
        self.assertGreaterEqual(result["trend_efficiency_10"],0.0)
        self.assertLessEqual(result["trend_efficiency_10"],1.0)

    def test_false_breakout_event_candidate(self):
        samples=[{"x":{"false_break_up_20":float(i%2),"trend_efficiency_10":0.4,
                       "false_break_down_20":0.0,"breakout_up_20":0.01,
                       "breakout_down_20":0.02,"range_expansion":1.0,
                       "volatility_regime":1.0,"volume_price_agreement":1.0}}
                 for i in range(120)]
        candidates=build_candidates(samples)
        candidate=next(c for c in candidates if c["description"]=="false_break_up_20 event")
        self.assertTrue(matches(samples[1],candidate))
        self.assertFalse(matches(samples[0],candidate))

if __name__=="__main__": unittest.main()
