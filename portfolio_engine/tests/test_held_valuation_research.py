import copy
from datetime import date
from decimal import Decimal as D
import unittest

from portfolio_engine.fundamentals.held_valuation_research import (
    build, model_for, scenario, validate_packet, CONFIRMATIONS, COMMON_CONFIRMATIONS,
    FACTS, HYPOTHESES, historical_anchors, scope_blockers
)

CUT=date(2026,12,25)
PERIOD='2026-09-30'
HASH='a'*64
AH='b'*64
LH='c'*64
ISSUER='INN:1234567890'
REF=dict(pdf_sha256=HASH,period=PERIOD,url='https://example.test/filing.pdf')


def row(route='technology',issuer=ISSUER,ticker='TEST'):
    assessment=dict(basis='ifrs_basis_assertion_observed',review='review_text_no_qualification_detected',
                    unconfirmed_ocr_signals={},approved=False,eligible=False,valuation_packet_ready=False)
    return dict(issuer=issuer,tickers=[ticker],name='Test',route_candidate=route,
                gross_mark_rub='100',position_count=1,effective_period=PERIOD,effective_period_current=True,
                evidence_tier='historical_primary_numeric',primary_numeric=True,ttm_present=True,
                evidence=[dict(kind='primary_historical',period=PERIOD,module='primary',
                               fields={'revenue':['100','90'],'cfo':['25','30']},
                               historical_ttm={'cfo':'45'},source_refs=[REF],unit='USD million',
                               artifact_sha256=HASH)],forward_drivers_required=['margin'],
                current_reporting_scope=dict(status='assessed',assessment=assessment,source_ref=REF),
                scope_next_action=None,approved=False,eligible=False,valuation_packet_ready=False)


def artifacts(r):
    a=dict(research_only=True,trading_enabled=False,as_of=CUT.isoformat(),
           paper_observed_at='2026-12-25T10:00:00Z',ledger_sha256=HASH,state_sha256=HASH,coverage_sha256=HASH,
           rows=[dict(issuer=r['issuer'],tickers=r['tickers'],period=r['effective_period'],
                      primary_numeric=r['primary_numeric'],gross_mark_rub=r['gross_mark_rub'],
                      status=r['current_reporting_scope']['status'],assessment=r['current_reporting_scope']['assessment'],
                      ref=r['current_reporting_scope']['source_ref'])])
    l=dict(research_only=True,trading_enabled=False,as_of=CUT.isoformat(),
           paper_observed_at=a['paper_observed_at'],reporting_basis_artifact_sha256=AH,
           scope_audit_source_sha256=HASH,state_sha256=HASH,coverage_sha256=HASH,
           summary=dict(gross_mark_rub='100',issuers=1,positions=1),rows=[r])
    return l,a


def packet(r,model='corporate_fcff'):
    scope=[r['issuer'],'IFRS','RUB','million','ordinary']
    def source(day=PERIOD,**extra):return dict(date=day,published=CUT.isoformat(),seen=CUT.isoformat(),
                    url='https://example.test/source',sha256=HASH,locator='p. 7',scope=scope,**extra)
    basic=dict(shares='10',diluted_shares='10',debt='10',excess_cash='5',nonoperating_assets='0',
               minorities='5',other_senior_claims='0')
    v=dict(revenue='100',cash_opex='60',cash_operating_tax='10',delta_working_capital='5',cash_capex='10',
           wacc='0.2',terminal_next_fcff='15',growth='0')
    cases={}
    for name,rev,term in [('downside','95','10'),('base','100','15'),('upside','105','20')]:
        cases[name]=dict(status='explicit_hypothesis_not_forecast',rationale='test scenario',values=dict(v,revenue=rev,terminal_next_fcff=term))
    return dict(research_only=True,trading_enabled=False,issuer=r['issuer'],model=model,as_of=CUT.isoformat(),
        period_end=PERIOD,scope=scope,ledger_sha256=LH,reporting_pdf_sha256=HASH,ordinary_share_ticker=r['tickers'][0],
        confirmations={k:source(confirmed=True,reporting_pdf_sha256=HASH) for k in COMMON_CONFIRMATIONS+CONFIRMATIONS[model]},
        forward_driver_sources={'margin':source()},
        facts={k:source(CUT.isoformat() if k in ('shares','diluted_shares') else PERIOD,
                        status='reviewed_input_not_verified_by_this_tool',value=v) for k,v in basic.items()},
        cases=cases)


class HeldValuationTests(unittest.TestCase):
    def test_correct_models(self):
        for route,model in [('bank_or_bank_group','bank_ri_ddm'),('regulated_grid','regulated_grid_fcff'),
                            ('financial_or_holding','holding_sotp_nav'),('mining_metals_chemicals','corporate_fcff')]:
            self.assertEqual(model_for(row(route)),model)
        self.assertEqual(model_for(row('mining_metals_chemicals','INN:3906382033','ENPG')),'holding_sotp_nav')
        self.assertEqual(model_for(row('mining_metals_chemicals',ISSUER,'ENPG')),'corporate_fcff')

    def test_missing_packet_withholds(self):
        l,a=artifacts(row())
        report=build(l,a,CUT,LH,AH)
        r=report['rows'][0]
        self.assertEqual(r['blockers'],['missing_reviewed_scenario_packet'])
        self.assertEqual(r['conditional_scenarios'],[])
        self.assertIsNone(r['verified_fair_value_rub'])
        self.assertEqual(r['historical_anchors'][0]['unit'],'USD million')
        self.assertEqual(r['historical_anchors'][0]['reported_fields']['cfo'],['25','30'])
        self.assertEqual(report['summary']['verified_valuations'],0)

    def test_reviewed_hypothesis_packet_only_conditional(self):
        r=row();l,a=artifacts(r)
        report=build(l,a,CUT,LH,AH,{ISSUER:packet(r)})
        rs=report['rows'][0]
        self.assertEqual(rs['status'],'conditional_only')
        self.assertEqual(rs['conditional_scenarios'][1]['conditional_value_per_ordinary_share_rub'],D('6.5'))
        self.assertFalse(rs['approved']);self.assertIsNone(rs['verified_fair_value_rub'])
        self.assertEqual(report['summary']['verified_valuations'],0)

    def test_qualified_current_report_never_uses_packet(self):
        r=row();r['current_reporting_scope']['assessment']['review']='qualified_opinion_or_review_text'
        l,a=artifacts(r)
        report=build(l,a,CUT,LH,AH,{ISSUER:packet(r)})
        self.assertEqual(report['rows'][0]['status'],'withheld')
        self.assertIn('review_missing_or_qualified',report['rows'][0]['blockers'])
        self.assertFalse(report['rows'][0]['conditional_scenarios'])

    def test_limited_basis_never_uses_packet(self):
        r=row();r['current_reporting_scope']['assessment']['basis']='summary_disclosure';l,a=artifacts(r)
        self.assertIn('reporting_basis_or_disclosure_limited',build(l,a,CUT,LH,AH,{ISSUER:packet(r)})['rows'][0]['blockers'])

    def test_preferred_held_class_never_gets_ordinary_scenario(self):
        r=row('transport','INN:7706061801','TRNFP')
        l,a=artifacts(r)
        p=packet(r)
        report=build(l,a,CUT,LH,AH,{r['issuer']:p})
        v=report['rows'][0]
        self.assertIn('held_preferred_share_class_requires_separate_model',v['blockers'])
        self.assertEqual(v['conditional_scenarios'],[])
        with self.assertRaisesRegex(ValueError,'packet_identity'):validate_packet(r,'corporate_fcff',p,CUT,LH,['margin'])

    def test_wrong_ordinary_share_class_rejected(self):
        r=row();p=packet(r);p['ordinary_share_ticker']='OTHER'
        with self.assertRaisesRegex(ValueError,'packet_identity'):validate_packet(r,'corporate_fcff',p,CUT,LH,['margin'])

    def test_wrong_hash_and_audit_scope_rejected(self):
        l,a=artifacts(row())
        with self.assertRaisesRegex(ValueError,'lineage'):build(l,a,CUT,LH,HASH)
        a['rows'][0]['tickers']=['OTHER']
        with self.assertRaisesRegex(ValueError,'identity'):build(l,a,CUT,LH,AH)

    def test_new_share_count_and_future_source(self):
        r=row();p=packet(r)
        p['facts']['shares']['date']=PERIOD
        with self.assertRaisesRegex(ValueError,'fact scope'):validate_packet(r,'corporate_fcff',p,CUT,LH,['margin'])
        p=packet(r);p['facts']['shares']['seen']='2027-01-01'
        with self.assertRaisesRegex(ValueError,'chronology'):validate_packet(r,'corporate_fcff',p,CUT,LH,['margin'])

    def test_missing_sector_driver_and_invalid_hypothesis(self):
        r=row();p=packet(r);p['forward_driver_sources']={}
        with self.assertRaisesRegex(ValueError,'driver'):validate_packet(r,'corporate_fcff',p,CUT,LH,['margin'])
        p=packet(r);p['cases']['base']['status']='forecast'
        with self.assertRaisesRegex(ValueError,'hypothesis'):validate_packet(r,'corporate_fcff',p,CUT,LH,['margin'])

    def test_grid_cash_bridge(self):
        p=packet(row());facts={k:D(v['value']) for k,v in p['facts'].items()}
        v=p['cases']['base']['values'];v=dict(v);v.pop('revenue');v.update(tariff_revenue='90',other_revenue='10')
        result=scenario('regulated_grid_fcff',facts,v)
        self.assertEqual(result['annual_hypothesis_fcff_million_rub'],D(15))
        self.assertEqual(result['conditional_value_per_ordinary_share_rub'],D('6.5'))

    def test_bank_capital_gate(self):
        facts=dict(common_book=D(1000),shares=D(10),capital_payout_limit=D('.7'))
        vals=dict(roe='.15',payout='.4',terminal_roe='.15',growth='.06',cost_of_equity='.2')
        result=scenario('bank_ri_ddm',facts,vals)
        self.assertGreater(result['conditional_value_per_ordinary_share_rub'],0)
        vals['growth']='0'
        with self.assertRaisesRegex(ValueError,'terminal capital payout cap'):scenario('bank_ri_ddm',facts,vals)

    def test_sotp_double_count_and_unit(self):
        f=dict(shares=D(10),unallocated_debt=D(10),unallocated_cash=D(3),unallocated_claims=D(0))
        a=dict(segment_id='A',unit='million RUB',value='100',basis='attributable_equity_nonoverlapping_hypothesis',rationale='assumed')
        b=dict(a,segment_id='B',value='50')
        self.assertEqual(scenario('holding_sotp_nav',f,{'parts':[a,b]})['conditional_value_per_ordinary_share_rub'],D('14.3'))
        with self.assertRaisesRegex(ValueError,'Duplicate'):scenario('holding_sotp_nav',f,{'parts':[a,a]})
        with self.assertRaisesRegex(ValueError,'incompatible'):scenario('holding_sotp_nav',f,{'parts':[a,dict(b,unit='million USD')]})

if __name__=='__main__':unittest.main()

class StructuralEventTests(unittest.TestCase):
    def test_t_acquisition_does_not_clear_by_calendar_or_ticker_only(self):
        target=row('bank_or_bank_group','INN:2540283195','T')
        blocker='post_reporting_acquisition_and_share_issue_requires_pro_forma'
        self.assertNotIn(blocker,scope_blockers(target,date(2026,12,25)))
        self.assertIn(blocker,scope_blockers(target,date(2026,12,26)))
        target['effective_period']='2026-12-31'
        self.assertIn(blocker,scope_blockers(target,date(2027,3,1)))
        self.assertNotIn(blocker,scope_blockers(row('bank_or_bank_group',ISSUER,'T'),date(2026,12,26)))
