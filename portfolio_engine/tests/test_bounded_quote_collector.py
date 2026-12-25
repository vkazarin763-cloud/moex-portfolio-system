from datetime import timedelta
from copy import deepcopy
import unittest
from portfolio_engine.tests.test_quote_synchronization import NOW, ts, paper, pos, normal, book, fixture
from portfolio_engine.paper.bounded_quote_collector import collect, accept, archive_retry_report, QUOTE, BOOK

class FakeClock:
    def __init__(self):self.t=0
    def clock(self):return self.t
    def now(self):return NOW+timedelta(seconds=self.t)
    def pause(self,t):self.t+=t

class CollectorTests(unittest.TestCase):
    def run_collect(self,positions,responses,**kw):
        c=FakeClock();calls=[];p=paper(positions);before=deepcopy(p)
        def fetch(endpoint,symbol,timeout):
            calls.append((symbol,endpoint,timeout))
            val=responses[(symbol,endpoint)]
            if isinstance(val,list): val=val.pop(0)
            if isinstance(val,Exception):raise val
            if callable(val):return val(c,timeout)
            return val
        r=collect(p,fetch,clock=c.clock,now=c.now,pause=c.pause,**kw)
        self.assertEqual(p,before);self.assertFalse(r['execution_allowed']);self.assertIsNone(r['full_synchronized_equity'])
        return r,calls
    def test_strict_no_retry(self):
        r,calls=self.run_collect({'A':pos()},{('A@MISX',QUOTE):normal('A')})
        self.assertEqual(len(calls),1);self.assertTrue(r['strict_complete'])
    def test_newest_wide_not_overwritten_by_old_narrow(self):
        r,calls=self.run_collect({'A':pos()},{('A@MISX',QUOTE):normal('A',ask='100.1',at=-2),('A@MISX',BOOK):book('A',at=-3)})
        self.assertEqual(r['decisions']['rejected_regression'],1)
        self.assertIn('A',r['wide_indicative']);self.assertNotIn('A',r['strict_marks'])
    def test_newer_narrow_recovers(self):
        r,_=self.run_collect({'A':pos()},{('A@MISX',QUOTE):normal('A',at=-150),('A@MISX',BOOK):book('A',at=-1)})
        self.assertEqual(r['strict_marks']['A']['source'],BOOK)
    def test_newer_wide_cannot_be_strict(self):
        r,_=self.run_collect({'A':pos()},{('A@MISX',QUOTE):normal('A',at=-150),('A@MISX',BOOK):book('A',ask='100.1',at=-1)})
        self.assertIn('A',r['wide_indicative'])
    def test_conflict_quarantined(self):
        r,_=self.run_collect({'A':pos()},{('A@MISX',QUOTE):normal('A',ask='100.1',at=-2),('A@MISX',BOOK):book('A',at=-2)})
        self.assertEqual(r['missing']['A'],'same_time_conflict')
    def test_crossed_future_and_missing_side(self):
        for invalid in (normal('A',at=1),normal('A',bid='100',ask='99'),dict(symbol='A@MISX',quote=dict(timestamp=ts(),bid={'value':'99'}))):
            r,_=self.run_collect({'A':pos()},{('A@MISX',QUOTE):invalid,('A@MISX',BOOK):book('A',at=-1)})
            self.assertTrue(r['strict_complete'])
            self.assertEqual(sum(r['decisions'].get(k,0) for k in ('rejected_invalid','request_or_parse_error')),1)
    def test_final_cutoff_and_selective_retry(self):
        def slow(c,timeout):c.pause(2);return normal('B')
        r,calls=self.run_collect({'A':pos(qty=-1),'B':pos()},{('A@MISX',QUOTE):[normal('A',at=-119),normal('A',at=-1)],('B@MISX',QUOTE):slow})
        self.assertEqual([x[:2] for x in calls],[('A@MISX',QUOTE),('B@MISX',QUOTE),('A@MISX',QUOTE)])
        self.assertTrue(r['strict_complete'])
    def test_final_cutoff_can_invalidate_earlier_mark(self):
        def slow(c,timeout):c.pause(3);return book('B',at=-1)
        r,_=self.run_collect({'A':pos(qty=-1),'B':pos()},{('A@MISX',QUOTE):normal('A',at=-119),('B@MISX',QUOTE):normal('B',at=-150),('B@MISX',BOOK):slow})
        self.assertEqual(r['missing']['A'],'stale_or_invalid_at_cutoff')
    def test_request_bound_short_first(self):
        r,calls=self.run_collect({'A':pos(),'B':pos(qty=-1)},{('B@MISX',QUOTE):normal('B',at=-150)},max_requests=1)
        self.assertEqual(len(calls),1);self.assertEqual(calls[0][0],'B@MISX');self.assertEqual(r['retry_requests'],0)
    def test_late_response_discarded(self):
        def late(c,timeout):c.pause(timeout+.1);return normal('A')
        r,calls=self.run_collect({'A':pos()},{('A@MISX',QUOTE):late},budget_seconds=1)
        self.assertEqual(r['decisions'],{'discarded_late_response':1});self.assertEqual(len(calls),1)
        self.assertLessEqual(calls[0][2],1);self.assertIn('A',r['missing'])
    def test_same_time_repeat_not_refreshed(self):
        r,_=self.run_collect({'A':pos()},{('A@MISX',QUOTE):normal('A',at=-150),('A@MISX',BOOK):book('A',at=-150)})
        self.assertEqual(r['decisions']['duplicate'],1);self.assertIn('A',r['missing'])
    def test_each_side_nonregressive_when_available(self):
        state={}
        a=dict(bid='99',ask='99.1',timestamp=ts(-10),newest_timestamp=ts(-1),bid_time=ts(-10),ask_time=ts(-1))
        b=dict(a,timestamp=ts(-9),newest_timestamp=ts(),bid_time=ts(),ask_time=ts(-9))
        self.assertEqual(accept(state,a,NOW,QUOTE)[0],'accepted_initial')
        self.assertEqual(accept(state,b,NOW,QUOTE)[0],'rejected_side_regression')
    def test_archive_report_no_live_claim(self):
        p,q,v=fixture();r=archive_retry_report(p,q,v)
        self.assertEqual(r['planned_retry_requests'],3);self.assertEqual(r['live_retry_requests'],0)
        self.assertIsNone(r['live_recovered_marks'])
        self.assertEqual(r['identical_repeat_simulations'],{'duplicate_no_source_refresh':3})
    def test_ledger_regression_not_marked(self):
        r,_=self.run_collect({'A':pos(age=1,mark='100')},{('A@MISX',QUOTE):normal('A',at=-2),('A@MISX',BOOK):book('A',at=-2)})
        self.assertEqual(r['missing']['A'],'ledger_regression_or_price_conflict')
