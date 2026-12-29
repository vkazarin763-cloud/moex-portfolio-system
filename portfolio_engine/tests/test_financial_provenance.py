"""No provider or storage access. Reissue synthetic pins to exercise semantic checks."""
from dataclasses import replace
from datetime import datetime, timezone, timedelta
import unittest

from portfolio_engine.paper import financial_provenance as fin
from portfolio_engine.tests.financial_fixture import financial, receipt

NOW = datetime(2026,12,20,tzinfo=timezone.utc)
IDENTITY = ("TEST","INN:0000000001","RU0000000001")


def example(sector="industrial"):
    return financial(*IDENTITY,NOW,sector)


def route(f, proofs=None):
    if proofs is None:
        proofs=(receipt(f,NOW),)
    return fin.validate(f,proofs,*IDENTITY,NOW)


class Provenance(unittest.TestCase):
    def test_models_are_not_prices(self):
        for sector in fin.ROUTES:
            r=route(example(sector))
            self.assertEqual(r.route,fin.ROUTES[sector])
            self.assertIsNone(r.scenario)

    def test_model_conflict(self):
        for sector in ("bank","holding"):
            f=example(sector)
            f["facts"]=example()["facts"]
            with self.assertRaises(ValueError):
                route(f)
            f=example(sector)
            f["route"]="corporate_fcff"
            with self.assertRaises(ValueError):
                route(f)

    def test_cash_and_capital(self):
        for sector,k,v in (("industrial","capex",-100),("industrial","fcf",-400),
                           ("bank","capital_payout_limit",.1),("bank","common_book",0),
                           ("holding","unallocated_debt",1000),("holding","segments",{})):
            f=example(sector)
            f["facts"][k]=v
            with self.subTest(k=k),self.assertRaises(ValueError):
                route(f)

    def test_timing_and_scope(self):
        future=(NOW+timedelta(seconds=1)).isoformat()
        for k,v in (("scale",1000000),("scale",True),("currency","USD"),
                    ("perimeter","RAS_PARENT"),("share_class","preferred"),("version","revised"),
                    ("revision",1),("revision",False),("published_at",future),("known_at",future),
                    ("known_at","2026-12-01"),("period","2026-11-01T00:00:00Z"),
                    ("as_of",future),("issuer","TEST"),("isin","RU0000000002"),
                    ("content_sha256","0"*64),("schema","v0"),("industry","bank")):
            f=example()
            f[k]=v
            with self.subTest(k=k),self.assertRaises(ValueError):
                route(f)

    def test_receipt_source(self):
        f=example()
        r=receipt(f,NOW)
        for proofs in ((),(r,r),(vars(r),),(replace(r,document=b"changed"),),
                       (replace(r,reviewed_at=(NOW+timedelta(hours=1)).isoformat()),),
                       (replace(r,issuer="INN:9999999999"),),(replace(r,expires=NOW.isoformat()),)):
            with self.assertRaises(ValueError):
                route(f,proofs)
        f["facts"]["net_income"]+=1
        with self.assertRaises(ValueError):
            route(f,(r,))


class IndustrialPolicy(unittest.TestCase):
    def setUp(self):
        from portfolio_engine.tests.test_paper import Paper
        self.p=Paper()
        self.p.setUp()

    def run_book(self,proofs):
        from portfolio_engine.paper.book import cycle
        p=self.p
        return cycle(p.book,p.market,p.inputs,p.news,p.now,True,financial=proofs)[0]

    def test_sector_bypass(self):
        self.assertEqual(len(self.run_book(self.p.proofs())["fills"]),1)
        for alias in ("BANK","bank","banks","financial","holding"," bank ","unknown",None):
            self.p.row["sector"]=alias
            with self.subTest(alias=alias):
                self.assertFalse(self.run_book(self.p.proofs())["fills"])

    def test_untrusted_or_changed_scenario(self):
        proofs=self.p.proofs()
        self.p.row["receipt"]=vars(proofs[0])
        self.assertFalse(self.run_book(())["fills"])
        del self.p.row["receipt"]
        self.assertFalse(self.run_book((replace(proofs[0],scenario=None),))["fills"])
        self.p.row["value_12m"]=1000
        self.assertFalse(self.run_book(proofs)["fills"])

    def test_primary_contradictions(self):
        for key,value in (("issuer_key","SNGS"),("reporting_currency","USD"),("unit","million RUB"),
                          ("profit",100),("period_end","2026-09-29"),("retrieved","2026-12-19T00:00:00Z")):
            self.setUp()
            self.p.row[key]=value
            with self.subTest(key=key):
                self.assertFalse(self.run_book(self.p.proofs())["fills"])

    def test_no_automatic_exit(self):
        self.p.book=self.p.step()
        self.p.now+=timedelta(seconds=5)
        self.p.row["value_12m"]=100
        result=self.run_book(())
        self.assertEqual(result["fills"],self.p.book["fills"])
        self.assertTrue(result["positions"])
