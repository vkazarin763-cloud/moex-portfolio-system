import unittest
from copy import deepcopy
from portfolio_engine.fundamentals import forward_valuation_gate as v

class Gate(unittest.TestCase):
    def test_real_gate(self):
        r=v.build()
        self.assertEqual((r["issuers"],r["forecasts"],r["verified_fair_values"]),(6,10,0))
        self.assertFalse(r["trading"])
        self.assertTrue(all(x["conditional_rub_per_share"] is None and x["missing"] for x in r["rows"]))
        bank={x["ticker"]: x for x in r["rows"]}
        self.assertEqual(bank["SBER"]["sector_route"],"financial")
        self.assertEqual(bank["DOMRF"]["sector_route"],"financial")
        self.assertIn("RPBU_profit_is_not_IFRS_group_owner_profit",bank["SBER"]["missing"])
        self.assertNotEqual(bank["NVTK"]["model"],bank["SBER"]["model"])

    def test_synthetic_range(self):
        r=v.build(synthetic=True)
        self.assertEqual(len(r["synthetic_examples"]),2)
        for x in r["synthetic_examples"]:
            self.assertTrue(x["synthetic"])
            self.assertFalse(x["eligible"])
            self.assertIsNone(x["verified_fair_value"])
            lo,hi=map(v.num,x["range_rub_per_share"])
            self.assertLess(lo,hi)

    def test_nonpositive(self):
        x=v.fixtures()[0]
        x["ev_bridge"]["debt"]="10000000"
        self.assertEqual(v.analyze_synthetic(x)["status"],"withheld_nonpositive_residual")

    def test_non_synthetic(self):
        x=v.fixtures()[0]
        for edit in [{"synthetic":False},{"ticker":"X5"}]:
            with self.assertRaises(ValueError):
                v.analyze_synthetic(dict(x,**edit))

    def test_share_scope(self):
        x=v.fixtures()[0]
        for edit in [{"outstanding_shares":"0"},{"outstanding_shares":"3.5"},{"equal_claims":False},{"scope":"consolidated"},{"currency":"USD"},{"unit":"billion RUB"},{"outstanding_shares":"NaN"},{"outstanding_shares":True}]:
            with self.subTest(edit=edit),self.assertRaises(ValueError):
                v.analyze_synthetic(dict(x,**edit))

    def test_terminal_scope(self):
        x=v.fixtures()[0]
        for edit in [{"discount":"0.02"},{"growth":"0.25"},{"terminal_next":"1"},{"annual_fcff":["100"]},{"annual_fcff":["100","100","0"]}]:
            z=deepcopy(x)
            z["scenarios"]["stress"].update(edit)
            with self.assertRaises(ValueError):
                v.analyze_synthetic(z)

    def test_bridge_incomplete(self):
        x=v.fixtures()[0]
        x["ev_bridge"].pop("minorities")
        with self.assertRaises(ValueError):
            v.analyze_synthetic(x)

    def test_lease_basis(self):
        x=v.fixtures()[0]
        x["lease_basis"]="unknown"
        with self.assertRaises(ValueError):
            v.analyze_synthetic(x)

    def test_bank_no_fcff(self):
        x=v.fixtures()[1]
        x["scenarios"]["base"]["annual_fcff"]=["123"]
        with self.assertRaises(ValueError):
            v.analyze_synthetic(x)

    def test_bank_capital_gate(self):
        x=v.fixtures()[1]
        x["capital_payout_review_fixture"]=False
        with self.assertRaises(ValueError):
            v.analyze_synthetic(x)

    def test_mixed_scenarios(self):
        x=v.fixtures()[0]
        x["scenarios"]["stress"],x["scenarios"]["upside"]=x["scenarios"]["upside"],x["scenarios"]["stress"]
        with self.assertRaises(ValueError):
            v.analyze_synthetic(x)

if __name__=="__main__":
    unittest.main()
