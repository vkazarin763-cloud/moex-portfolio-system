import unittest
from scripts.close_location_persistence_e08 import quantile, bucket_for, detect_events, fit_buckets

class E08Tests(unittest.TestCase):
    def test_linear_quantile(self):
        self.assertAlmostEqual(quantile([0,1,2,3],0.5),1.5)
    def test_train_buckets(self):
        t={"cumulative_return_q33":-0.01,"cumulative_return_q67":0.01}
        self.assertEqual(bucket_for(-0.02,t),"falling")
        self.assertEqual(bucket_for(0,t),"flat")
        self.assertEqual(bucket_for(0.02,t),"rising")
    def test_detect_three_positive_clv(self):
        rows=[{"date":f"2024-01-0{i}","high":11,"low":9,"close":10} for i in range(1,5)]
        for r in rows[1:]: r["close"]=10.9
        ev=detect_events({"X":rows})
        self.assertEqual(len(ev),1)
        self.assertEqual(ev[0]["clv_sign"],1)
    def test_zero_range_is_ignored(self):
        rows=[{"date":f"2024-01-0{i}","high":10,"low":10,"close":10} for i in range(1,5)]
        self.assertEqual(detect_events({"X":rows}),[])
    def test_train_only_threshold_count(self):
        es=[{"signal_date":f"{y}-01-01","cumulative_return":v} for y,v in
            [(2021,0.01),(2022,0.02),(2023,0.03),(2024,0.04)]*30]
        result=fit_buckets(es)
        self.assertEqual(result["train_events"],120)

if __name__=="__main__": unittest.main()
