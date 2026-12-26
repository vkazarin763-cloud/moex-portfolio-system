import tempfile,unittest
from datetime import datetime,date,timedelta,timezone
from pathlib import Path
from .observer import Paper,cycle
from .registry import Hypothesis
from .test_finam import dec,quote

class FakeClient:
    def __init__(self,now,quota=True):self.now=now;self.goodquota=quota;self.calls=[]
    def connect(self):self.calls.append('connect')
    def quota(self):return {'MarketDataService.bars':200,'MarketDataService.last_quote':200} if self.goodquota else {}
    def bars(self,symbol,t):
        self.calls.append('bars');prev=date(2026,12,27);bars=[]
        for i in range(50):
            d=prev-timedelta(days=49-i);price=100+i
            bars.append({'timestamp':d.isoformat()+'T00:00:00Z','open':dec(price),'high':dec(price+2),'low':dec(price-1),'close':dec(price+1),'volume':dec(1000)})
        return {'symbol':symbol,'bars':bars}
    def quote(self,symbol):self.calls.append('quote');return quote(symbol,self.now)

class ObserverTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name);self.p=Paper(root/'state.db');self.cal=root/'calendar.py';self.cal.write_text("print('06:50 23:50')\n")
        self.t=datetime(2026,12,28,4,0,tzinfo=timezone.utc);self.day=self.t.date();self.window=(self.t-timedelta(minutes=2),self.t+timedelta(minutes=10));self.prev=date(2026,12,27);self.prior=self.t-timedelta(days=1)
        self.empty={'schema':1,'research_only':True,'trade_enabled':False,'candidates':[]}
        self.h=Hypothesis('relative_strength',20,100,2,'A momentum hypothesis')
        self.manifest=dict(self.empty,candidates=[{'id':self.h.id,'rules':self.h.rule_dict(),'registered_at':'2026-12-25T10:00:00Z','triage':'FORWARD_DATA_COLLECTION_CANDIDATE','verified_edge':False,'evidence_sha256':'b'*64}])
    def tearDown(self):self.temp.cleanup()
    def run_cycle(self,client,m,now=None):
        return cycle(self.p,self.day,self.window,self.prev,self.prior,str(self.cal),lambda:client,lambda:m,lambda:now or self.t)
    def test_empty_manifest_probe_only(self):
        c=FakeClient(self.t);r=self.run_cycle(c,self.empty)
        self.assertEqual(r['status'],'NO_CANDIDATES_DATA_PROBE_OK');self.assertEqual(c.calls,['connect','bars','quote']);self.assertEqual(r['entries'],0)
        self.assertEqual(self.run_cycle(c,self.empty)['status'],'ALREADY_CLAIMED')
    def test_unseen_candidate_waits_next_complete_signal_bar(self):
        c=FakeClient(self.t);r=self.run_cycle(c,self.manifest)
        self.assertEqual(r['active_candidates'],0);self.assertEqual(r['entries'],0)
    def test_eligible_candidate_real_time_observation(self):
        self.p.ingest_manifest(self.manifest,self.prior-timedelta(days=1));c=FakeClient(self.t);r=self.run_cycle(c,self.manifest)
        self.assertEqual(r['status'],'OBSERVED');self.assertEqual(r['entries'],1);self.assertEqual(r['valid_histories'],6);self.assertEqual(self.p.active()[0]['payload']['due'],'2026-12-30')
    def test_missing_quota_no_data_calls(self):
        c=FakeClient(self.t,False);r=self.run_cycle(c,self.empty)
        self.assertEqual(r['status'],'DATA_UNAVAILABLE');self.assertEqual(c.calls,['connect'])
    def test_missed_window_no_api(self):
        c=FakeClient(self.t);r=self.run_cycle(c,self.empty,self.window[1]+timedelta(seconds=1))
        self.assertEqual(r['status'],'OUTSIDE_WINDOW');self.assertFalse(c.calls)
