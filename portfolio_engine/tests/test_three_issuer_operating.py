import unittest
from portfolio_engine.fundamentals import three_issuer_operating as m

class TestThreeIssuerOperating(unittest.TestCase):
    def test_mrkv(self):
        r=m.mrkv({},{"cfo":"18505.369","purchases":"-19712.008","cfo_less_purchases":"-1206.639"})
        self.assertEqual(r["q3_current_prior"]["operating_profit"],[945638,4076638])
        self.assertEqual(r["operating_profit_if_opex_plus_5pct_other_equal_thousand"],"5923155.20")
        self.assertEqual(r["historical_ttm_after_purchases_mln"],"-1206.639")
    def test_gmkn(self):
        r=m.gmkn({},{"cfo":"468004","purchases":"-227566","financing_interest":"-105500","lease_principal":"-6605","cfo_less_purchases_and_financing_payments":"128333"})
        self.assertEqual(r["copper_total_incl_zabaykal_tonnes_current_prior"],[366874,365234])
        self.assertIsNone(r["management_2027_plan"]["quantified_production_impact"])
        self.assertEqual(r["historical_ttm_cash_mln"]["after_purchases_financing_interest_and_lease"],"128333")
    def test_scope_and_integrity(self):
        for raw in (b"{}",b'{"rows":[]}'):
            with self.assertRaisesRegex(ValueError,"ledger hash"): m.report(raw)
        with self.assertRaisesRegex(ValueError,"issuer/period"): m.archive({"rows":[]},"MRKV")
        with self.assertRaisesRegex(ValueError,"TTM cash bridge"): m.mrkv({},{"cfo":"1","purchases":"-1","cfo_less_purchases":"3"})
    def test_no_nonpositive_baseline(self):
        with self.assertRaises(ValueError): m.delta_pct(1,0)
