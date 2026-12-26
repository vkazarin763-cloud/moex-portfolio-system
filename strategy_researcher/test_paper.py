from datetime import datetime,timedelta,timezone
from pathlib import Path
import tempfile,unittest
from .registry import Hypothesis
from .paper import Paper
from .test_finam import quote
from .finam import parse_quote

class PaperTests(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory();self.path=Path(self.d.name)/'paper.db';self.p=Paper(self.path)
        self.t=datetime(2026,12,28,7,5,tzinfo=timezone.utc)
        self.h=Hypothesis('relative_strength',20,100,2,'A momentum hypothesis')
        self.m={'schema':1,'trade_enabled':False,'research_only':True,'candidates':[{'id':self.h.id,'rules':self.h.rule_dict(),'registered_at':'2026-12-26T17:00:00Z','triage':'FORWARD_DATA_COLLECTION_CANDIDATE','verified_edge':False,'evidence_sha256':'a'*64}]}
    def tearDown(self):self.d.cleanup()
    def q(self,t):return parse_quote(quote('SBER@MISX',t),'SBER@MISX',t,t-timedelta(seconds=5),t+timedelta(seconds=5))
    def test_registration_and_session_lock(self):
        ids=self.p.ingest_manifest(self.m,self.t)
        self.assertEqual(self.p.eligible(ids,self.t-timedelta(days=1)),{})
        self.assertIn(self.h.id,Paper(self.path).eligible(ids,self.t+timedelta(days=1)))
        self.assertTrue(self.p.claim('2026-12-28',self.t));self.assertFalse(Paper(self.path).claim('2026-12-28',self.t))
    def test_entry_close_restart(self):
        self.p.ingest_manifest(self.m,self.t-timedelta(days=1));q=self.q(self.t)
        self.assertTrue(self.p.enter(self.h.id,'SBER@MISX','2026-12-28','2026-12-30',q,self.t,self.t,prior_open=self.t-timedelta(hours=12),window_start=self.t-timedelta(seconds=5),window_end=self.t+timedelta(seconds=5)))
        self.assertFalse(Paper(self.path).enter(self.h.id,'SBER@MISX','2026-12-28','2026-12-30',q,self.t,self.t,prior_open=self.t-timedelta(hours=12),window_start=self.t-timedelta(seconds=5),window_end=self.t+timedelta(seconds=5)))
        ticket=self.p.active()[0];exit_t=self.t+timedelta(days=2)
        with self.assertRaises(ValueError):self.p.close(ticket,'2026-12-31',self.q(exit_t),exit_t,window_start=exit_t-timedelta(seconds=5),window_end=exit_t+timedelta(seconds=5))
        r=Paper(self.path).close(ticket,'2026-12-30',self.q(exit_t),exit_t,window_start=exit_t-timedelta(seconds=5),window_end=exit_t+timedelta(seconds=5))
        self.assertLess(r['net_return'],r['gross_return']); self.assertEqual(self.p.summary()['closed_quote_marks'],1)
    def test_missing_exit_not_backfilled(self):
        self.p.ingest_manifest(self.m,self.t-timedelta(days=1));self.p.enter(self.h.id,'SBER@MISX','2026-12-28','2026-12-30',self.q(self.t),self.t,self.t,prior_open=self.t-timedelta(hours=12),window_start=self.t-timedelta(seconds=5),window_end=self.t+timedelta(seconds=5))
        ticket=self.p.active()[0];self.p.unresolved(ticket,'2026-12-30','no fresh quote')
        t=self.t+timedelta(days=2)
        with self.assertRaises(ValueError):self.p.close(ticket,'2026-12-30',self.q(t),t,window_start=t-timedelta(seconds=5),window_end=t+timedelta(seconds=5))
        self.assertEqual(self.p.summary()['closed_quote_marks'],0)
    def test_late_quote_is_rejected(self):
        self.p.ingest_manifest(self.m,self.t-timedelta(days=1))
        with self.assertRaises(ValueError):self.p.enter(self.h.id,'SBER@MISX','2026-12-28','2026-12-30',self.q(self.t),self.t+timedelta(seconds=1),self.t+timedelta(seconds=1),prior_open=self.t-timedelta(hours=12),window_start=self.t-timedelta(seconds=5),window_end=self.t+timedelta(seconds=5))
