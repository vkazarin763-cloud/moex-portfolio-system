import unittest
from datetime import date
from decimal import Decimal as D
from portfolio_engine.fundamentals import anticipatory_macro_context as a
from portfolio_engine.tests.test_held_valuation_research import row

class MacroContextTest(unittest.TestCase):
    def row(self):
        r=row('oil_gas','INN:7717133960','RNFT')
        r['evidence'][0]['unit']='RUB million'
        r['evidence'][0]['fields'].update(long_debt=['1000','900'],short_debt=['500','400'])
        return r
    def test_debt_sensitivity_not_forecast(self):
        r=a.debt_exposure(self.row(),D('.7'))
        self.assertEqual(r['gross_reported_borrowings_rub_million'],'1500.000')
        self.assertEqual(r['repricing_assumptions'][2]['additional_annual_pre_tax_interest_rub_million'],'10.500')
        self.assertEqual(r['status'],'conditional_sensitivity_only')
    def test_bank_and_conflict(self):
        r=self.row();r['route_candidate']='bank_or_bank_group'
        self.assertEqual(a.debt_exposure(r,D('.7'))['status'],'financial_sector_specific_balance_sheet_required')
        r=self.row();e=dict(r['evidence'][0]);e['fields']={'long_debt':['800','700'],'short_debt':['100','90']}
        r['evidence'].append(e)
        self.assertEqual(a.debt_exposure(r,D('.7'))['status'],'no_unique_current_gross_borrowing_anchor')
    def test_revision_and_event_guards(self):
        with self.assertRaises(ValueError): a.extract_survey(b'bad')
        with self.assertRaises(ValueError): a.extract_calendar(b'<p>no schedule</p>')
        html='<p>18 декабря 2026 года 14,00% годовых 30 декабря 2026 года 12 февраля 2027 года 13:30 по московскому времени</p>'
        r=a.extract_calendar(html.encode())
        self.assertIsNone(r['events'][0]['time_moscow'])
        self.assertEqual(r['events'][2]['status'],'estimated_watch_window_not_confirmed')
    def test_context_blocks_weights(self):
        r=self.row();l=dict(research_only=True,trading_enabled=False,as_of='2026-12-25',paper_observed_at='2026-12-25T10:00:00Z',rows=[r],summary=dict(issuers=1,gross_mark_rub='100'))
        s={'metrics':{'policy_rate_annual_mean_pct':{'change':'0.7'}}}
        out=a.build(l,'a'*64,date(2026,12,26),s,{})
        self.assertEqual(out['summary']['event_specific_consensus_verified'],0)
        self.assertEqual(out['summary']['proposed_weight_changes'],0)
        self.assertEqual(out['sensitivity_per_1bn_rub_repriced_annual_million'],'7.000')
        self.assertFalse(out['rows'][0]['execution_allowed'])
        with self.assertRaises(ValueError):a.build(l,'a'*64,date(2027,1,1),s,{})
