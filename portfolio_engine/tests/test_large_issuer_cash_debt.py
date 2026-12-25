import unittest
from decimal import Decimal as D
from portfolio_engine.fundamentals.large_issuer_cash_debt import combine, extract

class CashDebtTest(unittest.TestCase):
    def test_expanded_bridge(self):
        def p(x):return [D(x),D(x)]
        r=combine({'cfo':p(100),'purchases':p(-50),'capitalized_interest':p(-20),'capitalized_supplier_interest':p(-5),'financing_interest':p(-25),'financing_supplier_interest':p(-5)})
        self.assertEqual(r['cfo_less_purchases'],p(50))
        self.assertEqual(r['cfo_less_purchases_and_capitalized_interest'],p(25))
        self.assertEqual(r['cash_after_reported_purchases_and_interest'],p(-5))
    def test_interest_already_in_cfo(self):
        r=combine({'cfo':[D(12),D(10)],'purchases':[D(-10),D(-9)],'interest_paid':[D(-3),D(-1)]})
        self.assertEqual(r['cfo_less_purchases'],[D(2),D(1)])
        self.assertNotIn('cash_after_reported_purchases_and_interest',r)
    def test_debt_scope(self):
        r=combine({k:[D(x),D(x)] for k,x in {'cfo':10,'ppe':-2,'intangibles':-1,'cash':3,'long_debt':20,'short_debt':8,'long_lease':4,'short_lease':1}.items()})
        self.assertEqual(r['borrowings_less_cash'],[D(25),D(25)])
        self.assertEqual(r['borrowings_and_leases_less_cash'],[D(30),D(30)])
    def test_archive_revision(self):
        with self.assertRaisesRegex(ValueError,'archive hash'):extract(b'x',{'raw_sha256':'invalid'},None)
