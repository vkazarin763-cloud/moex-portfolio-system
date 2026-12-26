import unittest
from datetime import date
from unittest.mock import patch
from portfolio_engine.fundamentals import business_driver_scenarios as b

class BusinessDriverIntegration(unittest.TestCase):
    def test_build_three_issuers(self):
        r=b.build(date(2026,12,26))
        self.assertEqual(r["summary"], dict(issuers=3,scenario_issuers=3,case_count=9,approved_valuations=0,verified_expected_returns=0))
        self.assertTrue(r["research_only"])
        self.assertFalse(r["trading_enabled"])
        for x in r["rows"]:
            self.assertFalse(x["eligible"])
            self.assertFalse(x["approved"])
            self.assertIsNone(x["verified_fair_value_rub"])
    def test_no_retroactive_vintage(self):
        for d in (date(2026,12,25),date(2027,1,1)):
            with self.assertRaises(ValueError): b.build(d)
    def test_wrong_issuer_blocks(self):
        with patch.dict(b.MODELS, {"PHOR": b.MODELS["GCHE"]}):
            r=b.build(date(2026,12,26))
        self.assertEqual(r["rows"][0]["status"],"blocked")
        self.assertEqual(r["summary"]["scenario_issuers"],2)
    def test_no_approval(self):
        row=b.MODELS["YDEX"](date(2026,12,26))
        row["approved"]=True
        with self.assertRaises(ValueError):b.check(row,"YDEX")
