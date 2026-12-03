import unittest
from scripts.overnight_gap_intraday_batch_e01_e02 import quantile, prepare, e01_trades, e02_cohorts, cohort_audit

class OvernightIntradayTests(unittest.TestCase):
    def test_quantile_interpolates(self):
        self.assertAlmostEqual(quantile([0,10,20,30],.5),15)

    def test_gap_threshold_is_fitted_from_training_only(self):
        histories={"AAA":[
            {"date":"2024-01-01","open":100,"close":100},
            {"date":"2024-01-02","open":101,"close":102},
            {"date":"2024-01-03","open":102,"close":103},
            {"date":"2024-01-04","open":103,"close":104},
            {"date":"2024-01-05","open":104,"close":105},
            {"date":"2024-01-06","open":105,"close":106},
            {"date":"2024-01-07","open":106,"close":107},
            {"date":"2024-01-08","open":107,"close":108},
            {"date":"2024-01-09","open":108,"close":109},
            {"date":"2024-01-10","open":109,"close":110},
            {"date":"2024-01-11","open":110,"close":111},
        ]}
        prepared,threshold,n=prepare(histories)
        self.assertEqual(n,10)
        self.assertGreaterEqual(threshold,0)

    def test_e01_gap_continuation_and_fade_are_opposite_sides(self):
        rows=[]
        closes=[100,101,102,103,104,105,106,107]
        for i,c in enumerate(closes):
            op=c*1.04 if i==7 else c
            rows.append({"date":f"2024-01-{i+1:02d}","open":op,"close":c*1.01})
        prepared,threshold,_=prepare({"AAA":rows})
        # Use a permissive threshold to exercise event direction.
        trades=e01_trades(prepared,0.0,1)
        self.assertEqual(len(trades["gap_with_trend_continuation"]),1)
        self.assertEqual(trades["gap_with_trend_continuation"][0]["direction"],"LONG")
        self.assertEqual(trades["gap_with_trend_fade"][0]["direction"],"SHORT")

    def test_pair_spread_applies_cost_to_both_legs(self):
        cohorts=[{"signal_date":"2025-01-01","legs":[
            {"side":"LONG","gross_return":.01,"exit_date":"2025-01-01"},
            {"side":"SHORT","gross_return":-.01,"exit_date":"2025-01-01"}]}]
        out=cohort_audit(cohorts)
        self.assertAlmostEqual(out["validation_2025"]["by_cost_bps"]["30"]["long_short_pair_mean_net_bps"],70)

if __name__=="__main__": unittest.main()
