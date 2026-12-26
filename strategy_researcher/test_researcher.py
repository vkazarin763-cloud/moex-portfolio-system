import unittest
from dataclasses import asdict
from datetime import date,timedelta
from .registry import Hypothesis,register
from .screen import Bar, evaluate,score,validate_panel


def history(n=20,offset=0):
    return [Bar((date(2024,1,1)+timedelta(days=i)).isoformat(),100+i+offset,102+i+offset,99+i+offset,101+i+offset,1000) for i in range(n)]

class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.h=Hypothesis('relative_strength',2,0,2,'Persistent trend hypothesis')
        self.p={'A':history(),'B':history(offset=20)}
    def test_registration_dedupes(self):
        p=asdict(self.h); q=dict(p,rationale='Different words, identical mechanism')
        r=register([p,q],'2026-12-26T15:40:00Z'); self.assertEqual(len(r),1)
        self.assertEqual(register([q],'2026-12-26T15:40:01Z',[r[0]['id']]),[])
    def test_unsafe_specs(self):
        p=asdict(self.h)
        for mutation in ({'family':'exec'},{'direction':'SHORT'},{'lookback':True},{'hold_sessions':0},{'threshold_bp':1001},{'arbitrary_code':'x'}):
            with self.assertRaises((ValueError,TypeError)): register([dict(p,**mutation)],'2026-12-26T15:40:00Z')
        with self.assertRaises(ValueError): register([p]*13,'2026-12-26T15:40:00Z')
    def test_causality(self):
        a=self.p['A']; b=list(a)
        b[6]=Bar(a[6].day,1000,1001,999,1000,1000)
        self.assertEqual(score(self.h,a,5),score(self.h,b,5))
    def test_costs_monotonic_and_no_promotion(self):
        a=evaluate(self.h,self.p,'2024-01-05','2024-01-20',0)
        b=evaluate(self.h,self.p,'2024-01-05','2024-01-20',30)
        self.assertGreater(a['trade_count'],0); self.assertGreater(a['net_return'],b['net_return']); self.assertFalse(b['eligible_for_paper']); self.assertFalse(b['trade_enabled'])
    def test_exact_entry_exit(self):
        p={'A':history()}; r=evaluate(self.h,p,'2024-01-04','2024-01-07',0,max_positions=1)
        self.assertEqual(r['trade_count'],1); self.assertAlmostEqual(r['net_return'],106/104-1)
    def test_empty_trades_are_not_profit_evidence(self):
        h=Hypothesis('gap_fade',2,100,1,'Gap rejection hypothesis')
        r=evaluate(h,self.p,'2024-01-05','2024-01-20',30)
        self.assertEqual(r['trade_count'],0); self.assertIsNone(r['win_rate']); self.assertFalse(r['eligible_for_paper'])
    def test_unaligned_and_duplicate(self):
        with self.assertRaises(ValueError): validate_panel({'A':history(),'B':history()[1:]})
        with self.assertRaises(ValueError): validate_panel({'A':[history()[0]]*2})
        with self.assertRaises(ValueError): Bar('2024-01-01',5,4,3,5,10)
    def test_every_seed_validates(self):
        import json
        from pathlib import Path
        records=register(json.loads(Path(__file__).with_name('seeds.json').read_text()),'2026-12-26T15:40:00Z')
        self.assertEqual(len(records),6)

if __name__=='__main__': unittest.main()
