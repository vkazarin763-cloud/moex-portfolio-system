import unittest
from scripts.relative_strength_batch_c import rank_on_date, make_cohorts, cohort_stats

def histories_fixture():
    histories={}
    # Ten symbols meet the same minimum cross-section requirement as production.
    scales=[1.06,1.05,1.04,1.03,1.02,0.98,0.97,0.96,0.95,0.94]
    for idx,scale in enumerate(scales):
        symbol=f"S{idx:02d}"
        rows=[]
        for i in range(150):
            px=100*(scale**i)
            rows.append({"date":f"{i:04d}","open":px,"high":px*1.01,
                         "low":px*.99,"close":px})
        histories[symbol]=rows
    return histories

class RelativeStrengthTests(unittest.TestCase):
    def test_cross_section_ranks_top_and_bottom(self):
        h=histories_fixture()
        maps={s:{r["date"]:i for i,r in enumerate(rows)} for s,rows in h.items()}
        result=rank_on_date(h,maps,"0129",20)
        self.assertIsNotNone(result)
        self.assertIn("S00",result["top"])
        self.assertIn("S09",result["bottom"])

    def test_future_bars_do_not_change_historical_rank(self):
        h=histories_fixture()
        maps={s:{r["date"]:i for i,r in enumerate(rows)} for s,rows in h.items()}
        a=rank_on_date(h,maps,"0129",20)
        for rows in h.values():
            rows[-1]["close"]*=100
        b=rank_on_date(h,maps,"0129",20)
        self.assertEqual(a["top"],b["top"])
        self.assertEqual(a["bottom"],b["bottom"])

    def test_equal_weighted_pair_adds_long_and_short_pnl(self):
        cohorts=[{"long":[{"gross_return":0.01}],"short":[{"gross_return":0.01}]}]
        result=cohort_stats(cohorts,30)
        self.assertAlmostEqual(result["long_short_spread"]["mean_net_bps_equal_weighted_pair"],70.0)

    def test_no_overlapping_cohort_signal_dates(self):
        h=histories_fixture()
        cs=make_cohorts(h,20,5)
        dates=[c["signal_date"] for c in cs]
        self.assertEqual(len(dates),len(set(dates)))
        self.assertTrue(all(int(b)-int(a)>=5 for a,b in zip(dates,dates[1:])))

if __name__=="__main__": unittest.main()
