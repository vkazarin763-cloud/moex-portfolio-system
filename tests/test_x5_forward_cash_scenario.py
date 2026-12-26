import unittest
from copy import deepcopy
from decimal import Decimal as D
from portfolio_engine.fundamentals import x5_forward_cash_scenario as x

class X5Forward(unittest.TestCase):
    def test_real_sources_reconcilable(self):
        r=x.report()
        self.assertEqual(r["historical_residual_million"],"18255.00")
        self.assertEqual(r["issued_less_voting"],25575922)
        self.assertEqual(r["actual_facts"]["dividend_total_rub"]//204,245996950)
        self.assertEqual(r["actual_facts"]["net_debt_pre_ifrs16"],361104)
        self.assertFalse(r["eligible"])
        self.assertIsNone(r["verified_fair_value"])

    def test_real_cases(self):
        r=x.report()
        cases={c["case"]:c for c in r["cases"]}
        self.assertEqual(cases["stress"]["status"],"withheld_negative_residual")
        self.assertIsNone(cases["stress"]["conditional_distribution_PV_million"])
        for c in (cases["reference"],cases["upside"]):
            self.assertGreater(D(c["normalization_rub_per_voting_count"]),D(c["normalization_rub_per_issued_share"]))
            self.assertGreater(D(c["conditional_distribution_PV_million"]),0)
        self.assertGreater(D(cases["upside"]["cash_after_investing_before_debt_service_million"]),
                           D(cases["reference"]["cash_after_investing_before_debt_service_million"]))
        self.assertEqual(r["V2_inputs"]["base"],"5169377.045")

    def test_bad_evidence(self):
        for edit in [{"scope":"IFRS16"},{"ocf_before_wc":1},{"issued_ordinary":0},{"voting_count":1},
                     {"current_outstanding_verified":True},{"short_debt_pre_ifrs16":1},{"net_debt_pre_ifrs16":999999},
                     {"dividend_total_rub":1}]:
            with self.subTest(edit=edit),self.assertRaises(ValueError):
                x.report(dict(deepcopy(x.FACTS),**edit))

    def test_no_silent_revisions(self):
        with self.assertRaises(ValueError):
            x.report(dict(x.FACTS,rate_10y_pct="17.50"))
        self.assertEqual(x.report(),x.report())
