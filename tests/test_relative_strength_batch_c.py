import unittest
from scripts.relative_strength_batch_c import rank_on_date, make_cohorts

def histories_fixture():
    histories={}
    for symbol,scale in (("AAA",1.04),("BBB",1.02),("CCC",0.98),("DDD",0.96)):
        rows=[]
        for i in range(150):
            px=100*(scale**i)
            rows.append({"date":f"{2020+i//365:04d}-{(i%365)//30+1:02d}-{(i%30)+1:02d}",
                "open":px,"high":px*1.01,"low":px*.99,"close":px})
        # Replace generated labels with unique, sortable daily identifiers.
        for i,row in enumerate(rows): row["date"]=f"{i:04d}"
        histories[symbol]=rows
    return histories

class RelativeStrengthTests(unittest.TestCase):
    def test_cross_section_ranks_top_and_bottom(self):
        h=histories_fixture()
        maps={s:{r["date"]:i for i,r in enumerate(rows)} for s,rows in h.items()}
        result=rank_on_date(h,maps,"0129",20)
        self.assertIsNotNone(result)
        self.assertIn("AAA",result["top"])
        self.assertIn("DDD",result["bottom"])

    def test_future_bars_do_not_change_historical_rank(self):
        h=histories_fixture()
        maps={s:{r["date"]:i for i,r in enumerate(rows)} for s,rows in h.items()}
        a=rank_on_date(h,maps,"0129",20)
        for rows in h.values():
            rows[-1]["close"]*=100
        b=rank_on_date(h,maps,"0129",20)
        self.assertEqual(a["top"],b["top"])
        self.assertEqual(a["bottom"],b["bottom"])

    def test_no_overlapping_cohort_signal_dates(self):
        h=histories_fixture()
        cs=make_cohorts(h,20,5)
        dates=[c["signal_date"] for c in cs]
        self.assertEqual(len(dates),len(set(dates)))
        self.assertTrue(all(int(b)-int(a)>=5 for a,b in zip(dates,dates[1:])))

if __name__=="__main__": unittest.main()
