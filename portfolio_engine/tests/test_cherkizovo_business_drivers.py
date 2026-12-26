import unittest
from datetime import date
from decimal import Decimal as D
from portfolio_engine.fundamentals.cherkizovo_business_drivers import build, history, scenario, roll, M26
class TestGCHE(unittest.TestCase):
    def test_exact_anchors(self):
        h=build(date(2026,12,26))['historical']; s=h['ttm_ending_2026_09_30_issuer_release']; j=h['ttm_ending_2026_06_30_exact_IFRS']
        for k,v in [('revenue','302178.000'),('adjusted_ebitda','67830.000'),('adjusted_fcf','22224.000')]:self.assertEqual(s[k],v)
        for k,v in [('cfo','43854.000'),('cash_purchases','22777.000'),('cfo_less_cash_purchases','21077.000'),('cash_interest_paid','20479.000'),('owner_profit','37145.000')]:self.assertEqual(j[k],v)
    def test_no_shock_identity(self):
        a,_=history(); s=scenario(a,['0']*8)
        for k,j in [('revenue','revenue'),('adjusted_ebitda_proxy','adjusted_ebitda'),('adjusted_fcf_sensitivity_proxy','adjusted_fcf')]:self.assertEqual(s[k],a[j])
    def test_stress_order_and_guards(self):
        r=build(date(2026,12,26)); s=r['scenarios']; self.assertTrue(r['research_only']); self.assertFalse(r['trading_enabled']); self.assertFalse(r['approved']); self.assertEqual(r['verified_fair_values'],0)
        for k in ('revenue','adjusted_ebitda_proxy','adjusted_fcf_sensitivity_proxy'):
            self.assertLess(D(s['downside'][k]),D(s['base'][k])); self.assertLess(D(s['base'][k]),D(s['upside'][k]))
        self.assertLess(D(s['downside']['adjusted_fcf_sensitivity_proxy']),0)
    def test_feed_and_funding_sensitivity(self):
        a,_=history(); s=[0]*8; b=scenario(a,s); s[2]=1
        self.assertEqual(b['adjusted_ebitda_proxy']-scenario(a,s)['adjusted_ebitda_proxy'],a['adjusted_cogs']*D('.003'))
        s=[0]*8;s[5]=100
        self.assertEqual(b['adjusted_fcf_sensitivity_proxy']-scenario(a,s)['adjusted_fcf_sensitivity_proxy'],D(M26['net_debt'])/100)
    def test_fail_closed(self):
        for d in (date(2026,12,25),date(2027,1,1)):
            with self.assertRaises(ValueError):build(d)
        a,_=history()
        with self.assertRaises(ValueError):scenario(a,['NaN']*8)
        with self.assertRaises(ValueError):scenario(a,[-100]*8)
        with self.assertRaises(ValueError):roll({'x':1},{},{'x':1},['x'])
