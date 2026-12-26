import unittest
from datetime import date
from decimal import Decimal as D
from portfolio_engine.fundamentals import phosagro_business_drivers as p
class PhosagroBusinessDriverTests(unittest.TestCase):
    def test_exact_disclosed_ttm(self):
        _,h=p.historical(); self.assertEqual(h['revenue'],D(577953)); self.assertEqual(h['sulfur'],D(85451)); self.assertEqual(h['cfo'],D(28723)); self.assertEqual(p.metrics(h)['cfo_less_purchases'],D(-50339)); self.assertEqual(p.metrics(h)['cfo_less_purchases_capitalized_interest_lease'],D(-59754))
    def test_corruption(self):
        _,h=p.historical(); h['cash_interest']+=1
        with self.assertRaises(ValueError): p.verify(h)
    def test_mix_and_no_claim(self):
        r=p.build(date(2026,12,26)); self.assertTrue(r['research_only']); self.assertFalse(r['trading_enabled']); self.assertFalse(r['approved_valuation']); self.assertIsNone(r['fair_value']); self.assertFalse(r['historical']['physical_FY2025']['realized_price_verified']); self.assertIn('qualified',r['sources'][1]['note'])
    def test_case_price_and_cost_sensitivity(self):
        s=p.build(date(2026,12,26))['scenarios']; m=[s[k]['metrics_million_rub'] for k in ('downside','base','upside')]; self.assertEqual([x['revenue'] for x in m],['499414.727','588467.510','658188.577']); self.assertEqual([x['proxy_cfo_less_purchases'] for x in m],['-159803.526','-25192.911','80861.463']); self.assertGreater(D(m[0]['sulfur']),D(m[1]['sulfur'])); self.assertGreater(D(m[1]['sulfur']),D(m[2]['sulfur'])); self.assertTrue(all(x['status']=='explicit_hypothesis_not_forecast' for x in s.values()))
    def test_no_hindsight(self):
        for dt in (date(2026,12,25),date(2027,1,1)):
            with self.assertRaises(ValueError):p.build(dt)
