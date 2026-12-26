from decimal import Decimal as D
import unittest
from portfolio_engine.fundamentals import msng_operating_research as m

class TestMSNG(unittest.TestCase):
 def test_bridge(self):
    a=m.calculate(m.CURRENT,m.PRIOR)
    self.assertEqual(a["fuel_cost_change_mln"],"26396")
    self.assertEqual(a["opex_change_mln"],"35262")
    self.assertEqual(a["fuel_only_5pct_operating_profit_proxy_mln"],"-4296.45")
    self.assertEqual(a["revenue_increment_required_to_break_even_mln"],"4296.45")
    self.assertEqual(a["residual_other_operating_net_held_fixed_mln"],"-1627")
    self.assertEqual(a["scenarios"]["target"],"9M2027")
 def test_caution(self):
    a=m.calculate(m.CURRENT,m.PRIOR)
    s=a["scenarios"]
    self.assertEqual(s["status"],"illustrative_unweighted_shocks_not_calibrated_forecast")
    self.assertLess(D(s["rows"]["stress"]["operating_profit_proxy_mln"]),D(s["rows"]["upside"]["operating_profit_proxy_mln"]))
 def test_revenue(self):
    d=dict(m.CURRENT,revenue=225225)
    with self.assertRaises(ValueError): m.calculate(d,m.PRIOR)
 def test_vintage(self):
    with self.assertRaises(ValueError): m.calculate(m.CURRENT,m.PRIOR,"2026-10-01")
    with self.assertRaises(ValueError): m.calculate(m.CURRENT,m.PRIOR,"2027-01-01")
if __name__=="__main__":unittest.main()
