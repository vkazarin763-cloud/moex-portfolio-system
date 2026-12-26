import copy
import unittest
from decimal import Decimal as D
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json

from portfolio_engine.paper.budgeted_rebalance_report import audit, budgeted, exposures, score, run

NOW=datetime(2026,12,25,15,53,36,tzinfo=timezone.utc)
def ts(offset=0): return (NOW+timedelta(seconds=offset)).isoformat()

def sample():
    p=dict(research_only=True,trading_enabled=False,observed_at=ts(),
       book=dict(cash='350',equity='1000',valuation_complete=False,stale_marks=['C'],
                 positions={
                   'A':dict(qty=5,mark='100',mark_at=ts(-5),mark_fresh=True,mark_quality='execution_fresh',issuer='I1'),
                   'B':dict(qty=1,mark='100',mark_at=ts(-5),mark_fresh=True,mark_quality='execution_fresh',issuer='I2'),
                   'C':dict(qty=1,mark='100',mark_at=ts(-200),mark_fresh=False,mark_quality='stale',issuer='I3'),
                   'S':dict(qty=-1,mark='50',mark_at=ts(-5),mark_fresh=True,mark_quality='execution_fresh',issuer='I4')}))
    ledger=dict(research_only=True,trading_enabled=False,paper_observed_at=ts(),as_of='2026-12-25',rows=[])
    for t,position in p['book']['positions'].items():
        ledger['rows'].append(dict(issuer=position['issuer'],tickers=[t],
           route_candidate='G1' if t in ('A','S') else 'G2',gross_mark_rub=str(abs(position['qty'])*D(position['mark'])),
           primary_numeric=True,effective_period_current=True,effective_period='2026-09-30',
           evidence_tier='historical_primary_numeric',
           current_reporting_scope=dict(assessment=dict(basis='ifrs_basis_assertion_observed',
                 review='review_text_no_qualification_detected',unconfirmed_ocr_signals={}))))
    risk=dict(research_only=True,trading_enabled=False,source_observed_at=ts(),
              costs=dict(cost_adjusted_equity='990',additional_exchange='10',additional_broker='0',
                      buy_broker_pct='0',sell_broker_pct='.28',exchange_taker_pct_each_side='.03'))
    quotes=dict(research_only=True,trading_enabled=False,quotes={
       t:dict(bid='49.99' if t=='S' else '100',ask='50' if t=='S' else '100.1',
              timestamp=ts(-200 if t=='C' else -5),age_seconds=190 if t=='C' else 2,
              fresh_two_sided_at_capture=t!='C') for t in p['book']['positions']})
    quality=dict(research_only=True,trading_enabled=False,source_observed_at=ts(),model_equity='1000',
                 valuation=dict(at=ts(8),complete=False,count=3,total=4,equity=None,execution_allowed=False,
                    marks={t:dict(price='50' if t=='S' else '100',at=ts(-5),source='finam_quote') for t in ('A','B','S')},missing=['C']))
    return p,ledger,risk,quotes,quality

class BudgetedRebalance(unittest.TestCase):
    def direct(self):
        return {'L1':('I1','G1',1,D(500)),'L2':('I2','G2',1,D(100)),
                'L3':('I3','G2',1,D(100)),'S':('I4','G1',-1,D(50))}
    def test_budget_and_frozen_and_deterministic(self):
        p=self.direct()
        a,u,steps,gain=budgeted(p,{'L1','L2'},D(25))
        self.assertEqual(a,{'L1':D(475),'L2':D(125),'L3':D(100),'S':D(50)})
        self.assertEqual(u,D(25));self.assertEqual(steps,1);self.assertGreater(gain,0)
        self.assertEqual(sum(a.values()),D(750))
        self.assertEqual(budgeted(dict(reversed(list(p.items()))),{'L1','L2'},D(25)),(a,u,steps,gain))
        self.assertLess(score(exposures(p,a)),score(exposures(p,{t:r[3] for t,r in p.items()})))
    def test_short_never_mutable_and_empty_frozen(self):
        p=self.direct()
        with self.assertRaises(ValueError):budgeted(p,{'L1','S'},D(25))
        self.assertEqual(budgeted(p,set(),D(100))[1:3],(D(0),0))
    def test_aggregate_cost_and_no_orders(self):
        args=sample();before=copy.deepcopy(args)
        result=audit(*args)
        self.assertEqual(args,before)
        self.assertFalse(result['trading_enabled'])
        self.assertFalse(result['execution_allowed'])
        self.assertEqual(result['strict_quote_at_cycle_count'],3)
        self.assertEqual(result['blocked_long_or_short_reason_counts'],
             dict(quote_not_strict_or_mark_not_fresh=1,short_borrow_capacity_unverified=1))
        self.assertEqual(result['fundamental_return_tilt']['status'],'blocked_no_verified_forward_return_and_common_benchmark')
        c=result['scenarios'][0]
        self.assertEqual(c['mutable_existing_long_count'],2)
        self.assertEqual(c['cost']['one_way_model_mark_rub'],'7.50')
        self.assertEqual(c['cost']['estimated_broker_rub'],'0.03')
        self.assertEqual(c['cost']['estimated_exchange_rub'],'0.04')
        self.assertEqual(c['cost']['spread_increment_if_archived_bid_ask_reused_rub'],'0.01')
        self.assertEqual(c['cost']['estimated_total_increment_rub'],'0.08')
        self.assertEqual(c['risk_structure']['gross_rub'],'750.00')
        self.assertEqual(c['risk_structure']['short_rub'],'50.00')
        self.assertEqual(c['risk_structure']['long_rub'],'700.00')
        def keys(obj):
            if isinstance(obj,dict):
                return set(obj)|set().union(*(keys(v) for v in obj.values()))
            if isinstance(obj,list):
                return set().union(*(keys(v) for v in obj))
            return set()
        self.assertFalse(keys(result)&{'orders','target_quantities','target_weights','target_amounts','trades','ticker','qty'})
    def test_scope_and_tariff_guard(self):
        args=sample()
        args[1]['rows'][1]['current_reporting_scope']['assessment']['review']='qualified_opinion_or_review_text'
        args[2]['costs']['sell_broker_pct']='.27'
        r=audit(*args)
        self.assertEqual(r['additional_reporting_guard_frozen_count'],1)
        self.assertIsNone(r['scenarios'][0]['cost']['estimated_total_increment_rub'])
        self.assertEqual(r['scenarios'][3]['status'],'no_feasible_risk_reduction')
        self.assertEqual(r['scenarios'][3]['cost']['one_way_model_mark_rub'],'0.00')
    def test_source_time_and_valuation_mismatch(self):
        args=sample()
        args[4]['source_observed_at']=ts(1)
        with self.assertRaises(ValueError):audit(*args)
        args=sample()
        valuation=dict(research_only=True,trading_enabled=False,paper_observed_at=ts(),as_of='2026-12-25',ledger_sha256='wrong')
        with self.assertRaisesRegex(ValueError,'valuation_lineage'):audit(*args,valuation=valuation,ledger_sha='expected')
    def test_cli_and_input_nonoverwrite(self):
        p,l,r,q,v=sample()
        with TemporaryDirectory() as d:
            root=Path(d);ledger=root/'ledger.json';out=root/'out.json'
            for path,data in ((root/'experimental-paper.json',p),(root/'portfolio-risk-cost.json',r),
                   (root/'experimental-quotes.json',q),(root/'portfolio-quality.json',v),(ledger,l)):
                path.write_text(json.dumps(data))
            b=ledger.read_bytes()
            result=run(root,ledger,out)
            self.assertEqual(result['input_sha256']['ledger'],hashlib.sha256(b).hexdigest())
            self.assertEqual(out.read_text().strip()[0],'{')
            with self.assertRaises(ValueError):run(root,ledger,ledger)
            self.assertEqual(ledger.read_bytes(),b)

    def test_historical_structural_event_blocks_reporting_guard(self):
        args=sample()
        rows=[]
        for r in args[1]['rows']:
            rows.append(dict(issuer=r['issuer'],tickers=r['tickers'],
                 gross_mark_rub=r['gross_mark_rub'],effective_period=r['effective_period'],
                 verified_fair_value_rub=None,blockers=['missing_reviewed_scenario_packet']))
        rows[0]['blockers'].append('post_reporting_acquisition_and_share_issue_requires_pro_forma')
        val=dict(research_only=True,trading_enabled=False,paper_observed_at=ts(),as_of='2026-12-25',
                 ledger_sha256='verified-input-digest',rows=rows,summary=dict(verified_valuations=0))
        result=audit(*args,val,'verified-input-digest')
        self.assertEqual(result['additional_reporting_guard_frozen_count'],1)
        self.assertEqual(result['scenarios'][3]['status'],'no_feasible_risk_reduction')
        self.assertEqual(result['fundamental_return_tilt']['verified_valuation_fields_observed'],0)
        val['summary']['verified_valuations']=1
        with self.assertRaisesRegex(ValueError,'valuation_count'):audit(*args,val,'verified-input-digest')
