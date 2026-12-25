from unittest import TestCase
from decimal import Decimal as D
from portfolio_engine.fundamentals.grid_cashflow_forecast import validate, ttm, sensitivity, consensus, match_rows, parse_layout, select_pair

def value(a,b=None):return {'value':a,'prior':a if b is None else b}

def valid():
    return {k:value(v) for k,v in dict(revenue=1000,opex=-800,ebit=200,transmission=850,contracts=970,lease_rev=30,da=100,pre_tax_interest_cash=300,cash_tax=-50,lease_interest=-5,cash_interest=-15,cfo_anchor=230,capex_anchor=-140).items()}

class ForecastTests(TestCase):
    def test_exact_income_cash_reconciliation(self):
        a=valid();self.assertEqual(validate(a),[])
        a['revenue']['value']=999;self.assertIn('revenue_bridge:value',validate(a))
        a=valid();a['cash_tax']['value']=-51;self.assertIn('cash_reconciliation:value',validate(a))
    def test_source_rows_must_be_complete(self):
        a=valid();a.pop('lease_rev');self.assertIn('missing:lease_rev',validate(a))
    def test_discontinued_activity_not_counted_as_revenue(self):
        a=valid();a['contracts']['prior']=1010;a['discontinued_rev']=value(0,-40);self.assertEqual(validate(a),[])
    def test_annual_plus_current_minus_prior(self):
        annual=valid(); current=valid();current['revenue']=value(1100,1000);current['transmission']=value(950,850);v=ttm(annual,current)
        self.assertEqual(v['revenue'],1100);self.assertEqual(v['transmission'],950);self.assertEqual(v['historical_cash_after_capex_before_interest'],110)
    def test_conditional_scenarios_not_trade_inputs(self):
        v=ttm(valid(),valid());s=sensitivity(v)
        self.assertEqual(len(s),3)
        self.assertTrue(all(not x['eligible'] and not x['approved'] for x in s))
        self.assertEqual(D(s[1]['cash_after_tax_capex_before_interest_proxy']),110)
        self.assertLess(D(s[0]['cash_after_tax_capex_before_interest_proxy']),D(s[1]['cash_after_tax_capex_before_interest_proxy']))
    def test_any_valid_extraction_conflict_blocks(self):
        c,conflict=consensus([({'revenue':(10,9)},True,'one'),({'revenue':(10,9)},True,'two'),({'revenue':(11,9)},True,'three')]);self.assertEqual(c,{});self.assertEqual(conflict,['revenue'])
    def test_duplicate_row_no_overwrite(self):
        self.assertEqual(match_rows([('выручка',(10,9)),('выручка',(10,9))],{'revenue'}),{})
    def test_incomplete_ttm_does_not_invent_zero(self):
        a=valid();a.pop('cash_tax')
        with self.assertRaises(ValueError):ttm(a,valid())

    def test_calendar_rollover_does_not_drop_fresh_interim(self):
        from datetime import date
        state={'progress':{'annual':{'issuer':'I','year':2025,'months':12},'interim':{'issuer':'I','year':2026,'months':9}}}
        self.assertEqual([x[0] for x in select_pair(state,'I',date(2027,1,2))],['annual','interim'])
        state['progress']['newer']={'issuer':'I','year':2026,'months':12}
        with self.assertRaises(ValueError):select_pair(state,'I',date(2027,1,2))
