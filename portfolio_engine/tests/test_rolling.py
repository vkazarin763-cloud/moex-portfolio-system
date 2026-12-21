import json
import unittest
from datetime import datetime, timezone
from portfolio_engine.cashflows.queue import DATA
from portfolio_engine.cashflows.rolling import rolling, attach
from portfolio_engine.paper.strategy import evaluate


class RollingTests(unittest.TestCase):
    def setUp(self):
        self.x,self.r=json.loads((DATA/"interim-2026.json").read_text())
        self.rows=self.x["inputs"]
        self.now=datetime(2026,12,22,tzinfo=timezone.utc)

    def test_primary(self):
        self.assertEqual(rolling(*self.rows,self.now)["values"]["cfo"],"335415")
        self.assertEqual(self.x["after_lease_proxy"],65084)
        self.assertEqual(rolling(*self.r["inputs"],self.now)["values"]["fcf"],"-234")

    def test_historical(self):
        with self.assertRaises(ValueError):
            rolling(*self.rows,self.now,"historical")
        for r in self.rows:
            r["source"].update(version_verified=True,published_at=r["source"]["retrieved_at"])
        rolling(*self.rows,self.now,"historical")
        for mode in ("paper","historical"):
            with self.assertRaises(ValueError):
                rolling(*self.rows,self.now.replace(month=9),mode)

    def test_mismatch(self):
        for k,v in (("scale",3),("currency","USD"),("end","2025-03-31"),("scope","other"),
                    ("values",{"debt":3}),("method","other")):
            with self.assertRaises(ValueError):
                rolling(*self.rows[:2],dict(self.rows[2],**{k:v}),self.now)

    def test_gate(self):
        for p in (self.x,self.r):
            with self.assertRaisesRegex(ValueError,"independent approval"):
                evaluate(p["ticker"],p["issuer_key"],{},dict(rolling_packet=p),self.now)

    def test_review_binding(self):
        p=self.x
        review={k:p[k] for k in ("issuer_key","period_start","period_end","scope","method")}
        review.update(approved=True,cashflow_verified=True,perimeter_verified=True,
                      source_hashes=[r["source"]["sha256"] for r in self.rows],
                      accounting_basis="IFRS_GROUP_TTM",unit="RUB",
                      primary={k:str(int(v)*1000000) for k,v in p["values"].items()})
        self.assertEqual(attach(review,p,self.now)["fcf"],"130259000000")
        review["source_hashes"][0]="0"*64
        with self.assertRaises(ValueError):
            attach(review,p,self.now)
