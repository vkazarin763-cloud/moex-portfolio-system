import unittest
from decimal import Decimal as D
from portfolio_engine.fundamentals.shared_cashflow_research import ttm,residual_sensitivity,cash_pair
class SharedCashflowTests(unittest.TestCase):
    def test_ttm(self):
        self.assertEqual(ttm((503328,150253),(172249,91740),(195689,76439)),(D(479888),D(165554)))
    def test_negative_residual(self):
        r=residual_sensitivity(80,100)
        self.assertEqual(r["residual"],"-20.00")
        self.assertEqual(r["scenarios"][-1]["residual"],"-38.00")
    def test_break_even(self):
        self.assertEqual(residual_sensitivity(100,75)["ocf_decline_to_break_even_pct"],"25.00")
    def test_zero_denominator(self):
        self.assertIsNone(residual_sensitivity(0,0)["coverage_ratio"])
    def test_invalid_outflow(self):
        with self.assertRaises(ValueError): cash_pair(10,-1)
    def test_nonfinite(self):
        with self.assertRaises(ValueError): cash_pair("NaN",1)
    def test_negative_ocf_stress(self):
        r=residual_sensitivity(-100,50)
        self.assertEqual(r["scenarios"][-1]["residual"],"-165.00")
    def test_recovery_threshold(self):
        r=residual_sensitivity(50,100)
        self.assertIsNone(r["ocf_decline_to_break_even_pct"])
        self.assertEqual(r["ocf_increase_to_break_even_pct"],"100.00")
