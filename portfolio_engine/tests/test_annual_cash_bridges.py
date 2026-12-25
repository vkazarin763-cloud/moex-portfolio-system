import json
import unittest
from decimal import Decimal as D
from datetime import date
from portfolio_engine.fundamentals.annual_cash_bridges import CATALOG, roll, derived, source_check, extract
from portfolio_engine.fundamentals.held_evidence_ledger import rows_from

class AnnualCashBridgeTest(unittest.TestCase):
    def test_rolling_window_is_not_annualization(self):
        annual=dict(cfo=[D(17),D(10)],purchases=[D(-20),D(-9)],lease_principal=[D(-3),D(-2)])
        current=dict(cfo=[D(15),D(18)],purchases=[D(-16),D(-11)],lease_principal=[D(-2),D(-1)])
        r=roll(annual,current)
        self.assertEqual(r['cfo_less_purchases'],D(-11));self.assertEqual(r['cfo_less_purchases_and_lease_principal'],D(-15))
    def test_advance_sensitivity_not_omitted(self):
        f=derived(dict(cfo=[D(20),D(10)],purchases=[D(-15),D(-10)],
          long_term_advances_received=[D(8),D(-1)],short_term_advances_received=[D(3),D(2)]))
        self.assertEqual(f['cfo_less_purchases_ex_customer_advance_changes'],[D(-6),D(-1)])
    def test_no_missing_rows_or_changed_hash(self):
        with self.assertRaises(ValueError):roll({'cfo':[D(5),D(6)]},{'cfo':[D(4),D(5)]})
        spec=json.loads(CATALOG.read_text())[0]
        with self.assertRaisesRegex(ValueError,'raw revision'):extract(b'x',spec,None)
    def test_direct_source_no_future_review(self):
        s=json.loads(CATALOG.read_text())[0]
        with self.assertRaisesRegex(ValueError,'future review'):source_check(s,{},date(2026,12,24))

    def test_explicit_mining_and_airline_financing_payments(self):
        a=dict(cfo=[D(30),D(10)],ppe=[D(-10),D(-3)],intangibles=[D(-2),D(-1)],exploration=[D(-3),D(-1)],lease_principal=[D(-4),D(-2)])
        x=derived(a)
        self.assertEqual(x['cfo_less_purchases_exploration_and_lease'],[D(11),D(3)])
        b=dict(cfo=[D(30),D(10)],purchases=[D(-10),D(-3)],financing_interest=[D(-8),D(-3)],financing_lease_interest=[D(-4),D(-1)],lease_principal=[D(-9),D(-2)])
        self.assertEqual(derived(b)['cfo_less_purchases_and_financing_payments'],[D(-1),D(1)])
        c=dict(cfo=[D(30),D(10)],purchases=[D(-10),D(-3)],construction_principal=[D(-21),D(-5)])
        self.assertEqual(derived(c)['cfo_less_purchases_and_construction_principal'],[D(-1),D(2)])
