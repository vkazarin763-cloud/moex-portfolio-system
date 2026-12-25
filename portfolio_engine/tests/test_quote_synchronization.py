from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import unittest

from portfolio_engine.paper.quote_synchronization import (
    audit_archived, assess_raw_snapshot, quote_state, interval, plan
)

NOW=datetime(2026,12,25,15,53,36,tzinfo=timezone.utc)
LATER=NOW+timedelta(seconds=8)
def ts(sec=0):return (NOW+timedelta(seconds=sec)).isoformat()

def q(bid='99',ask='99.1',age=5,cap_age=2):
    return dict(bid=bid,ask=ask,timestamp=ts(-age),age_seconds=cap_age,
                fresh_two_sided_at_capture=cap_age<=120 and D(ask)/D(bid)<=D('1.005'))

def paper(positions):
    return dict(research_only=True,trading_enabled=False,observed_at=ts(),
                book=dict(cash='900',equity='1000',positions=positions,
                      stale_marks=[t for t,p in positions.items() if not p['mark_fresh']]))

def pos(qty=1,mark='99',age=86400,kind='stale'):
    return dict(qty=qty,mark=mark,mark_at=ts(-age),mark_fresh=kind!='stale',mark_quality=kind)

def fixture():
    p=paper({'A':pos(age=5,kind='execution_fresh'),
             'B':pos(age=86400),'C':pos(age=86400),'D':pos(age=130,kind='valuation_only')})
    quotes=dict(research_only=True,trading_enabled=False,quotes={
        'A':q(),'B':q(age=500,cap_age=490),'C':q(ask='100.1'),'D':q(age=130,cap_age=90)})
    quality=dict(research_only=True,trading_enabled=False,source_observed_at=ts(),model_equity='1000',
                 valuation=dict(at=ts(8),complete=False,count=2,total=4,equity=None,execution_allowed=False,
                    marks={'A':dict(price='99',at=ts(-5),source='finam_quote'),
                           'B':dict(price='100',at=ts(2),source='finam_orderbook')},
                    missing=['C','D']))
    return p,quotes,quality

def normal(t,bid='99',ask='99.1',at=-2,bid_time=None,ask_time=None):
    raw=dict(symbol=t+'@MISX',quote=dict(timestamp=ts(at),bid={'value':bid},ask={'value':ask}))
    if bid_time is not None:raw['quote']['bid_time']=ts(bid_time)
    if ask_time is not None:raw['quote']['ask_time']=ts(ask_time)
    return raw

def book(t,bid='99',ask='99.1',at=-3,newest=None):
    return dict(symbol=t+'@MISX',orderbook=dict(rows=[
        dict(price={'value':bid},buy_size={'value':'1'},timestamp=ts(at)),
        dict(price={'value':ask},sell_size={'value':'1'},timestamp=ts(newest if newest is not None else at))]))


class QuoteSynchronizationTests(unittest.TestCase):
    def test_exact_cause_replay_and_wide_interval(self):
        p,qv,v=fixture();before=deepcopy((p,qv,v))
        r=audit_archived(p,qv,v)
        self.assertEqual((p,qv,v),before)
        self.assertEqual(r['summary']['noneligible_causes'],dict(source_already_stale_at_capture=1,fresh_but_wide_spread=1,aged_out_during_collection=1))
        self.assertEqual(r['summary']['strict_quote_at_cycle'],1)
        self.assertEqual(r['summary']['archive_quality_accepted'],2)
        self.assertEqual(r['summary']['archive_orderbook_accepted_not_raw_reverified'],1)
        self.assertEqual(r['summary']['indicative_coverage_including_archive'],3)
        self.assertEqual(r['summary']['unresolved_after_indicative'],['D'])
        self.assertFalse(r['wide_intervals']['C']['execution_allowed'])
        self.assertEqual(r['wide_intervals']['C']['signed_mark_interval_rub'],['99','100.1'])
        self.assertIsNone(r['full_synchronized_equity'])
        self.assertEqual(r['refresh_plan']['items'][0]['ticker'],'D')
        self.assertEqual(r['refresh_plan']['items'][0]['first_read_only_endpoint'],'quotes/latest')

    def test_archive_mismatched_overlay_price_and_identity(self):
        p,quotes,v=fixture();v['valuation']['marks']['A']['price']='100'
        with self.assertRaisesRegex(ValueError,'regressive|mismatch'):audit_archived(p,quotes,v)
        p,quotes,v=fixture();v['source_observed_at']=ts(-1)
        with self.assertRaisesRegex(ValueError,'snapshot'):audit_archived(p,quotes,v)

    def test_no_partial_equity(self):
        p,quotes,v=fixture();v['valuation']['equity']='1500'
        with self.assertRaisesRegex(ValueError,'partial equity'):audit_archived(p,quotes,v)

    def test_raw_oldest_side_time_rejected_and_fallback_accepted(self):
        p=paper({'A':pos()})
        raw=normal('A',bid_time=-150,ask_time=-1)
        r=assess_raw_snapshot(p,{'A':raw},{'A':book('A')},LATER)
        self.assertEqual(r['strict_valuation_marks']['A']['source'],'finam_orderbook')
        self.assertEqual(r['strict_valuation_marks']['A']['at'],ts(-3))
        self.assertFalse(r['strict_valuation_marks']['A']['execution_allowed'])

    def test_raw_quote_without_both_side_times_not_full_timestamp_coverage(self):
        p=paper({'A':pos()})
        r=assess_raw_snapshot(p,{'A':normal('A')},{},LATER)
        self.assertTrue(r['strict_complete'])
        self.assertFalse(r['full_two_sided_timestamp_coverage'])
        r=assess_raw_snapshot(p,{'A':normal('A',bid_time=-4,ask_time=-1)},{},LATER)
        self.assertTrue(r['full_two_sided_timestamp_coverage'])
        self.assertEqual(r['strict_valuation_marks']['A']['at'],ts(-4))

    def test_raw_future_newest_level_rejected(self):
        p=paper({'A':pos()})
        r=assess_raw_snapshot(p,{},{'A':book('A',newest=9)},LATER)
        self.assertFalse(r['strict_complete'])
        self.assertIn('future_timestamp',r['missing']['A'][0][1])

    def test_raw_newer_wide_quote_not_masked_by_narrow_older(self):
        p=paper({'A':pos(qty=-2)})
        r=assess_raw_snapshot(p,{'A':normal('A',ask='100.1',at=1)},{'A':book('A',at=-2)},LATER)
        self.assertFalse(r['strict_complete'])
        w=r['wide_indicative_intervals']['A']
        self.assertEqual(w['signed_mark_interval_rub'],['-200.2','-198'])
        self.assertEqual(w['adverse_reference_price'],'100.1')
        self.assertFalse(w['strict_synchronized_mark'])

    def test_raw_newer_extremely_wide_quote_not_used(self):
        p=paper({'A':pos()})
        r=assess_raw_snapshot(p,{'A':normal('A',ask='110',at=1)},{'A':book('A',at=-2)},LATER)
        self.assertFalse(r['strict_complete'])
        self.assertEqual(r['missing']['A'],[['finam_quote','fresh_spread_above_indicative_cap']])

    def test_same_time_conflict_no_cross_source_join(self):
        p=paper({'A':pos()})
        r=assess_raw_snapshot(p,{'A':normal('A',at=-2)},{'A':book('A',bid='99.1',ask='99.2',at=-2)},LATER)
        self.assertEqual(r['missing']['A'],[['sources','conflicting_same_time_quotes']])

    def test_regression_to_old_or_equal_changed_price_blocked(self):
        p=paper({'A':pos(mark='100',age=5,kind='execution_fresh')})
        for ago in (-5,-6):
            r=assess_raw_snapshot(p,{'A':normal('A',at=ago)},{},LATER)
            self.assertFalse(r['strict_complete'])
        self.assertFalse(assess_raw_snapshot(p,{'A':normal('OTHER')},{},LATER)['strict_complete'])

    def test_unknown_payload_held_universe_rejected(self):
        with self.assertRaisesRegex(ValueError,'nonheld'):
            assess_raw_snapshot(paper({'A':pos()}),{'B':normal('B')},{},LATER)

    def test_quote_state_future_and_invalid_sides(self):
        self.assertIn('future_timestamp',quote_state(q(age=-10),LATER)['flags'])
        self.assertFalse(quote_state({'timestamp':ts(),'bid':'NaN','ask':'100'},NOW)['valid'])
        self.assertIn('crossed_book',quote_state(dict(q(),bid='101'),NOW)['flags'])

    def test_retry_plan_bounded_shorts_first(self):
        rows=[dict(ticker='A',qty=1,gross_model_mark_rub='1000',strict_quote_at_cycle=False,
                noneligible_cause='source_already_stale_at_capture',quality_overlay_status='missing'),
              dict(ticker='B',qty=-1,gross_model_mark_rub='1',strict_quote_at_cycle=False,
                noneligible_cause='aged_out_during_collection',quality_overlay_status='missing')]
        r=plan(rows,1)
        self.assertEqual(r['planned_first_reads'],1)
        self.assertEqual(r['items'][0]['ticker'],'B')
        self.assertEqual(r['remaining_unplanned'],1)

if __name__=='__main__':unittest.main()
