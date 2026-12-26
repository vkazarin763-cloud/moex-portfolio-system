import copy
from datetime import date
import unittest
from portfolio_engine.fundamentals import portfolio_research_dispatch as d
from portfolio_engine.fundamentals import held_thesis_change_monitor as m
from portfolio_engine.fundamentals.held_thesis_audit import observations
from portfolio_engine.fundamentals.held_valuation_research import model_for
from portfolio_engine.tests.test_held_valuation_research import row

DAY='2026-12-26'; PAPER='2026-12-25T10:00:00+00:00'
LH='a'*64; TH='b'*64; VH='c'*64
def safe(**kw):return dict(research_only=True,trading_enabled=False,**kw)

def fixture(day=DAY,change=False):
    pairs=list(d.ROUTE_BY_KEY.items())[:8]
    L=[];T=[];V=[]
    for i,((ticker,issuer),route) in enumerate(pairs):
        r=row(route,issuer,ticker);r['gross_mark_rub']=str(100+i);r['evidence'][0]['fields']['revenue']=['50','100'] if i==0 else ['100','90']
        r['evidence'][0]['source_refs'][0]['raw_sha256']='a'*64
        if change and i==0:r['evidence'][0]['fields']['revenue']=['45','100']
        L.append(r)
        T.append(dict(ticker=ticker,issuer=issuer,direction='LONG',gross_mark_rub=r['gross_mark_rub'],current_period=r['effective_period'],
                      current_reporting_scope=r['current_reporting_scope'],primary_numeric=True,evidence_tier=r['evidence_tier'],quality_flags=[],
                      original_entry_at='2026-12-22T00:00:00+00:00',original_fill_id='fill'+str(i),original_reason='test',original_risk='test',
                      approved=False,eligible=False,execution_allowed=False,valuation_packet_ready=False,historical_observations=observations(r)))
        V.append(dict(issuer=issuer,tickers=[ticker],effective_period=r['effective_period'],model=model_for(r),gross_mark_rub=r['gross_mark_rub'],
                      approved=False,eligible=False,valuation_packet_ready=False,blockers=['missing_reviewed_scenario_packet'],
                      sector_driver_requirements=['driver'],reviewed_confirmation_requirements=['scope']))
    l=safe(as_of=day,paper_observed_at=PAPER,rows=L,summary={'issuers':len(L),'positions':len(T),'gross_mark_rub':str(sum(100+i for i in range(len(L))))})
    t=safe(as_of=day,paper_observed_at=PAPER,rows=T,input_sha256={'reviewed_ledger':LH,'news':None})
    v=safe(as_of=day,paper_observed_at=PAPER,rows=V,ledger_sha256=LH)
    snapshot=m.current_snapshot(l,t,None,LH,TH,None)
    monitor=m.build(snapshot,day+'T12:00:00+00:00')
    return l,LH,t,TH,v,VH,monitor

class DispatchTests(unittest.TestCase):
    def test_budget_and_duplicate(self):
        f=fixture();r=d.build(*f)
        self.assertEqual(r['summary']['issuers'],8)
        self.assertEqual(r['summary']['routed'],8);self.assertEqual(r['summary']['selected'],5)
        self.assertEqual(r['summary']['verified_valuations'],0)
        self.assertTrue(all(not x['execution_allowed'] and not x['eligible'] for x in r['rows']))
        q=d.build(*f,previous=r);self.assertEqual(q['summary']['selected'],0);self.assertEqual(q['summary']['dispatched_today'],5)
        n=d.build(*fixture('2026-12-27'),previous=q)
        self.assertEqual(n['summary']['selected'],3)
        self.assertFalse(set(n['selected_issuer_ids'])&set(r['selected_issuer_ids']))
    def test_comparative_and_conflicts(self):
        f=fixture();r=f[0]['rows'][0];t=f[2]['rows'][0];c=d.same_statement_cues(r,t)
        self.assertTrue(any(x['metric']=='revenue' and x['cue']=='reported_decline_20pct' for x in c))
        t=copy.deepcopy(t);new=copy.deepcopy(t['historical_observations'][0]);new['module']='other';new['metrics']['revenue']=['90','100'];t['historical_observations'].append(new)
        self.assertTrue(any(x['cue']=='parallel_definitions_require_reconciliation' for x in d.same_statement_cues(r,t)))
        r['current_reporting_scope']['assessment']['review']='qualified'
        self.assertEqual(d.same_statement_cues(r,t),[])
    def test_no_bank_cash_cue(self):
        r=row('bank_or_bank_group','INN:7707083893','SBER')
        t={'historical_observations':observations(r)}
        t['historical_observations'][0]['metrics']['cfo']=['1','100']
        self.assertFalse(any(x['metric']=='cfo' for x in d.same_statement_cues(r,t)))
    def test_hash_and_trade_guards(self):
        f=fixture();f[4]['ledger_sha256']='bad'
        with self.assertRaises(ValueError):d.build(*f)
        f=fixture();f[0]['rows'][0]['approved']=True
        with self.assertRaises(ValueError):d.build(*f)
        f=fixture();r=d.build(*f);r['state']['daily_dispatched']=0
        with self.assertRaises(ValueError):d.build(*f,previous=r)
    def test_new_source_bypasses_cooldown_not_budget(self):
        r=d.build(*fixture())
        f=fixture('2026-12-27',True);n=d.build(*f,previous=r)
        issuer=f[0]['rows'][0]['issuer']
        self.assertIn(issuer,n['selected_issuer_ids'])
        self.assertLessEqual(n['summary']['selected'],5)
    def test_explicit_review_day_later_than_evidence(self):
        r=d.build(*fixture(),review_day=date(2026,12,27))
        self.assertEqual(r['evidence_as_of'],DAY)
        self.assertEqual(r['as_of'],'2026-12-27')
        with self.assertRaises(ValueError):d.build(*fixture(),review_day=date(2026,12,25))
    def test_known_redaction_waits_for_new_primary(self):
        f=fixture();l,lh,t,th,v,vh,_=f
        r=next(x for x in l['rows'] if x['tickers']==['UPRO'])
        r['primary_numeric']=False;r['evidence']=[]
        tr=next(x for x in t['rows'] if x['ticker']=='UPRO')
        tr.update(primary_numeric=False,historical_observations=[])
        monitor=m.build(m.current_snapshot(l,t,None,lh,th,None),DAY+'T12:00:00+00:00')
        out=d.build(l,lh,t,th,v,vh,monitor)
        u=next(x for x in out['rows'] if x['tickers']==['UPRO'])
        self.assertEqual(u['dispatch_status'],'waiting_for_source')
        self.assertNotIn(u['issuer'],out['selected_issuer_ids'])
