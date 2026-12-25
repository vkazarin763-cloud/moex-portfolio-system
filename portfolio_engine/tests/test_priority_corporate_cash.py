import unittest
from decimal import Decimal as D
from portfolio_engine.fundamentals.priority_corporate_cash import redactions,combine,extract
from portfolio_engine.fundamentals.held_evidence_ledger import action
class PriorityCashTest(unittest.TestCase):
    def test_explicit_redaction_not_zero(self):
        text='(в тысячах российских рублей)\nНа 30 июня 2026 года 2025 года\nИтого активы х 238 780 590'
        self.assertEqual(redactions(text,['итого активы'],'2026-06-30'),['итого активы'])
        for bad in ('0','12 345',''):
            with self.assertRaises(ValueError):redactions(text.replace(' х 238',' '+bad+' 238'),['итого активы'],'2026-06-30')
    def test_shown_prior_is_not_current(self):
        with self.assertRaises(ValueError):redactions('в тысячах российских рублей\n30 июня 2026 года 2025 года\nИтого активы 238780590',['итого активы'],'2026-06-30')
    def test_lease_and_interest(self):
        def p(x):return [D(x),D(x)]
        r=combine({'cfo':p(100),'ppe':p(-20),'intangibles':p(-10),'cash_interest_paid':p(-8),'lease_payments_financing':p(-15)})
        self.assertEqual(r['cfo_less_reported_purchases'],p(70))
        self.assertEqual(r['cfo_less_purchases_and_financing_lease_payments'],p(55))
    def test_no_cashflow_no_proxy(self):
        self.assertEqual(combine({'profit':[D(5),D(10)]}),{'profit':[D(5),D(10)]})
    def test_limited_basis_separate(self):
        self.assertEqual(action({'route_candidate':'transport'},{'limited_scope_historical'},True),'resolve_limited_reporting_basis_and_forward_drivers')
    def test_revision(self):
        with self.assertRaisesRegex(ValueError,'archive hash'):extract(b'x',{'raw_sha256':'invalid'},None)
