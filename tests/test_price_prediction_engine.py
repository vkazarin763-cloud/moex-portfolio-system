import unittest
from scripts.price_prediction_engine import features, make_samples, split_samples, metrics, label, interval_bounds

def bars(n=60):
    rows=[]; close=100.0
    for i in range(n):
        op=close*(1+(0.001 if i%2 else -0.001))
        close=close*(1+0.0005+(0.0002 if i%3 else -0.0001))
        rows.append({"date":f"2024-{1+i//28:02d}-{1+i%28:02d}","open":op,
            "high":max(op,close)*1.002,"low":min(op,close)*.998,"close":close,"volume":1000+i*10})
    return rows

class ForecastTests(unittest.TestCase):
    def test_features_do_not_read_future_bars(self):
        rows=bars(); before=features(rows,30); changed=[dict(x) for x in rows]
        for x in changed[31:]:
            x["close"]*=3; x["high"]*=3; x["low"]*=3; x["volume"]*=10
        self.assertEqual(before,features(changed,30))
    def test_horizon_targets_exact_future_session(self):
        rows=bars(); s=make_samples(rows,"TEST",3)[0]
        self.assertEqual(s["sample_date"],rows[20]["date"])
        self.assertEqual(s["target_date"],rows[23]["date"])
        self.assertAlmostEqual(s["y"],rows[23]["close"]/rows[20]["close"]-1)
    def test_splits_purge_cross_boundary_targets(self):
        rows=[{"sample_date":"2024-12-30","target_date":"2025-01-02"},
          {"sample_date":"2024-12-20","target_date":"2024-12-27"},
          {"sample_date":"2025-12-30","target_date":"2026-01-05"},
          {"sample_date":"2025-02-01","target_date":"2025-02-04"},
          {"sample_date":"2026-01-05","target_date":"2026-01-08"}]
        p=split_samples(rows)
        self.assertEqual([len(p[k]) for k in ("train","validation","test")],[1,1,1])
    def test_negative_prediction_interval_is_not_clipped_to_positive_returns(self):
        lower_return, upper_return, lower_price, upper_price = interval_bounds(100.0, 0.0, -0.03, 0.03)
        self.assertAlmostEqual(lower_return, -0.03)
        self.assertAlmostEqual(upper_return, 0.03)
        self.assertAlmostEqual(lower_price, 97.0)
        self.assertAlmostEqual(upper_price, 103.0)

    def test_metrics_and_direction_labels(self):
        m=metrics([.01,-.01],[.02,-.02])
        self.assertAlmostEqual(m["mae_bps"],100)
        self.assertEqual(m["directional_accuracy_pct"],100)
        self.assertEqual((label(.002),label(-.002),label(.0005)),(1,-1,0))

if __name__=="__main__": unittest.main()
