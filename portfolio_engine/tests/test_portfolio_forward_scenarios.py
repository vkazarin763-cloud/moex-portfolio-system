import copy
from datetime import date
from decimal import Decimal as D
import json
from unittest import TestCase
from unittest.mock import patch
from portfolio_engine.fundamentals import portfolio_forward_scenarios as m

class ForwardScenarios(TestCase):
    def anchor(self,trans=None):
        return dict(revenue=D(100),owner_profit=D(10),cfo=D(15),cash_purchases=D(9),
                    transmission=trans,extra_phor_investments=None)
    def test_grid_two_component_revenue(self):
        a=self.anchor(D(80));out=m.project(a,m.PROFILES['grid']['base'])
        self.assertEqual(out[0]['metrics']['revenue'],'109.000')
        self.assertEqual(out[0]['metrics']['owner_profit'],'10.900')
        self.assertEqual(out[0]['metrics']['cfo_less_cash_purchases'],'6.540')
        self.assertEqual([x['year'] for x in out],[2027,2028,2029])
    def test_cash_shortfall_and_extra_investments(self):
        a=dict(self.anchor(),cfo=D(4),cash_purchases=D(16),extra_phor_investments=D(2))
        r=m.project(a,m.PROFILES['PHOR']['base'])[0]['metrics']
        self.assertEqual(r['cfo_less_cash_purchases'],'-12.240')
        self.assertEqual(r['cfo_less_cash_purchases_and_separate_investment_rows'],'-14.280')
        self.assertEqual(r['revenue'],'102.000')
    def test_exact_row_digits_not_tolerated(self):
        m.assert_reviewed_line('Собственникам Компании 10 001 10 002',('собственникамкомпании',),[10001,10002])
        with self.assertRaisesRegex(ValueError,'digit mismatch'):
            m.assert_reviewed_line('Собственникам Компании 10 011 10 002',('собственникамкомпании',),[10001,10002])
        with self.assertRaisesRegex(ValueError,'sign'):
            m.assert_reviewed_line('Собственникам Компании (10 001) 10 002',('собственникамкомпании',),[10001,10002])
    def test_source_hash_mismatch(self):
        with self.assertRaisesRegex(ValueError,'raw revision'):m.extract_profit('MRKP',m.SPECS['MRKP'][0],b'x',None)
        with self.assertRaisesRegex(ValueError,'no longer match'):m.roll_reviewed('MRKP',[],None,None,None)
    def payload(self):
        return dict(research_only=True,trading_enabled=False,as_of='2026-12-25',paper_observed_at='2026-12-25T10:00:00Z',
                    rows=[dict(tickers=['YDEX'],issuer=m.IDENTITIES['YDEX'],gross_mark_rub='100',effective_period='2026-06-30')],
                    summary=dict(gross_mark_rub='100'))
    def test_registry_records_label_hypotheses(self):
        with patch.object(m,'historical',return_value=self.anchor()):
            r=m.build(json.dumps(self.payload()).encode(),date(2026,12,26))
        self.assertEqual(r['summary']['scenario_issuers'],1)
        self.assertEqual(r['summary']['forecast_records'],45)
        self.assertTrue(all(x['status']=='explicit_hypothesis_not_forecast' for x in r['forecast_records']))
        self.assertTrue(all(x['period_start']>x['forecast_as_of'] for x in r['forecast_records']))
        self.assertFalse(r['rows'][0]['approved']);self.assertIsNone(r['rows'][0]['verified_fair_value_rub'])
    def test_future_or_stale_snapshot_and_vintage(self):
        p=self.payload()
        for cutoff in (date(2026,12,25),date(2027,1,1)):
            with self.assertRaisesRegex(ValueError,'vintage'):m.build(json.dumps(p).encode(),cutoff)
        p['paper_observed_at']='2026-12-27T00:00:00Z'
        with self.assertRaisesRegex(ValueError,'stale or future'):m.build(json.dumps(p).encode(),date(2026,12,26))
    def test_no_silent_substitution_of_top_issuer(self):
        p=self.payload();p['rows'][0]['tickers']=['UNKNOWN']
        r=m.build(json.dumps(p).encode(),date(2026,12,26))
        self.assertEqual(r['summary']['scenario_issuers'],0)
        self.assertEqual(r['rows'][0]['status'],'blocked');self.assertEqual(r['forecast_records'],[])
