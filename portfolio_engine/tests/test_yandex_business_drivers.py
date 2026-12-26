import unittest
from datetime import date
from decimal import Decimal as D
from portfolio_engine.fundamentals import yandex_business_drivers as y

class YandexBusinessDriversTests(unittest.TestCase):
    def test_exact_historical(self):
        x=y.build(date(2026,12,26)); h=x['historical']; g=h['group']
        self.assertEqual(g['revenue'],'1169.600')
        self.assertEqual(g['adjusted_ebitda'],'250.000')
        self.assertEqual(g['ifrs_group_net_profit'],'135.900')
        self.assertEqual(h['cash_less_purchases'],'112.100')
        self.assertEqual(h['net_change_two_fintech_working_capital_lines'],'100.200')
        self.assertEqual(h['cash_less_purchases_and_lease_excluding_two_fintech_lines'],'-4.200')
        self.assertEqual(sum(v[0] for v in y.BLOCKS.values()),D('1311.5'))
        self.assertEqual(sum(v[1] for v in y.BLOCKS.values()),D('248.2'))
    def test_reconciliation_fail_closed(self):
        group=y.GROUP.copy(); group['block_revenue_elimination']=D('-140')
        with self.assertRaises(ValueError): y.validate(group=group)
        blocks=y.BLOCKS.copy(); blocks.pop('city')
        with self.assertRaises(ValueError): y.validate(blocks=blocks)
    def test_scenario_reconciliation_and_locks(self):
        x=y.build(date(2026,12,26))
        self.assertTrue(x['research_only']); self.assertFalse(x['trading_enabled'])
        self.assertEqual(x['approved_valuations'],0)
        self.assertEqual(x['verified_forecasts'],0)
        self.assertEqual([r['case'] for r in x['scenarios']],['downside','base','upside'])
        for case in y.CASES:
            r=y.scenario(case)
            self.assertEqual(r['revenue'],r['gross_block_revenue']+r['block_revenue_elimination'])
            self.assertEqual(r['adjusted_ebitda'],sum(v[1] for v in r['block_metrics'].values())+r['block_ebitda_adjustment'])
            self.assertEqual(r['conditional_cash_less_purchases_and_lease_proxy'],r['conditional_cash_conversion_proxy_not_ifrs_cfo']-r['cash_purchases_assumption']-r['lease_principal_assumption'])
            self.assertFalse(r['approved']); self.assertFalse(r['eligible']); self.assertFalse(r['verified_forecast'])
        self.assertLess(y.scenario('downside')['adjusted_ebitda'],y.scenario('base')['adjusted_ebitda'])
        self.assertLess(y.scenario('base')['adjusted_ebitda'],y.scenario('upside')['adjusted_ebitda'])
    def test_vintage(self):
        for d in (date(2026,12,25),date(2027,1,1)):
            with self.assertRaises(ValueError): y.build(d)
        self.assertEqual(len(y.build(date(2026,12,31))['scenarios']),3)
