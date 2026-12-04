import unittest
from scripts.batch_h_audit import qtile,build_panel,rolling_beta

class BatchHTests(unittest.TestCase):
    def test_quantile(self):
        self.assertAlmostEqual(qtile([0,10],.5),5)
    def test_market_panel_requires_ten_names(self):
        h={}
        for i in range(9):
            h[f"S{i}"]=[{"date":"2024-01-01","close":100},{"date":"2024-01-02","close":101}]
        dates,*_=build_panel(h)
        self.assertEqual(dates,[])
        h["S9"]=[{"date":"2024-01-01","close":100},{"date":"2024-01-02","close":99}]
        dates,returns,aligned,indices,proxy,breadth,dispersion,counts=build_panel(h)
        self.assertEqual(dates,["2024-01-02"])
        self.assertEqual(counts["2024-01-02"],10)
        self.assertAlmostEqual(breadth["2024-01-02"],.9)
    def test_beta_uses_prior_aligned_observations(self):
        dates=[f"2024-01-{i:02d}" for i in range(1,51)]
        aligned={"X":{d:2*i/100 for i,d in enumerate(dates)}}
        proxy={d:i/100 for i,d in enumerate(dates)}
        beta=rolling_beta("X",dates[-1],dates[:-1],aligned,proxy)
        self.assertAlmostEqual(beta,2.0)
if __name__=="__main__":unittest.main()

# Trigger the full Batch H workflow after all files are committed.

# Re-run after correcting H03's prior-trend/current-breadth definition.
