"""Synthetic only. Direct parity with the independently loaded pinned planner."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from .control import PIN, UNITS, Snapshot, digest, evaluate, plan_snapshot, planner

SOURCE = Path(os.environ["CONTROL_SOURCE"]) if os.getenv("CONTROL_SOURCE") else None
AT = "2026-12-20T12:00:00+00:00"


def fixture(strategy):
    identity = strategy.checkpoint()["identity"]
    quotes, rows = {}, {}
    for k in ("AFKS","GAZP","SBER"):
        issuer = next(g["issuer_key"] for g in identity["issuer_groups"] if k in g["tickers"])
        isin = next(i["isin"] for i in identity["instruments"] if i["secid"] == k)
        quotes[k] = dict(at=AT,open=True,level=1,isin=isin,lot=10,tick=.01,bid=100,ask=100,turnover=20000000)
        primary = dict(issuer_key=issuer,accounting_basis="IFRS_GROUP_TTM",unit="RUB",
                       reporting_currency="RUB",period_start="2025-10-01",period_end="2026-09-30",
                       cfo=500,capex=100,fcf=400)
        if k == "GAZP":
            primary.update(cfo=0,fcf=-100)
        rows[k] = dict(**primary,primary=primary.copy(),approved=True,sector="fixture",isin=isin,
                       published=AT,retrieved=AT,sha256="a"*64,url="https://example.org",
                       lot=10,broker_at=AT,tradable=True,nonqualified_allowed=True,events_clear=True,
                       events_at=AT,revenue=4000,profit=200,net_debt=20,ebitda=300,shares=50,
                       dividend_ps=0,roe=.2,previous_fcf=100,share_basis_verified=True,
                       valuation_verified=True,value_12m={"GAZP":50,"AFKS":140,"SBER":100}[k],
                       shortable=True,borrow_at=AT,borrow_apr=".1",borrow_qty=20)
    return dict(research=dict(at=AT,reports=dict(recalculated_count=3),discovery=dict(status="complete")),
                verified=dict(research_revision=1,rows=rows),market=dict(observed=AT,errors={},quotes=quotes),
                news=dict(at=AT,complete=True,watch=[]),book=dict(at=AT,cash=10000000,positions={"SBER":10}))


def pack(payload):
    slots = {k:dict(source="fixture",revision=1,as_of=AT,payload=v,sha256=digest(v)) for k,v in payload.items()}
    d = dict(schema="exact-control/1",strategy=PIN,units=UNITS,mode="synthetic",as_of=AT,
             universe=["AFKS","GAZP","SBER"],slots=slots)
    return json.dumps(dict(d,sha256=digest(d))).encode()


class Control(unittest.TestCase):
    def setUp(self):
        self.strategy = self.enterContext(planner(SOURCE))
        self.payload = fixture(self.strategy)

    def direct(self):
        p = self.payload
        return self.strategy.plan(p["market"]["quotes"],p["verified"]["rows"],p["news"],datetime.fromisoformat(AT))

    def parity(self):
        raw = pack(self.payload)
        targets, neutral, decisions = self.direct()
        with patch("requests.Session.request",side_effect=AssertionError("network")):
            r = evaluate(raw,SOURCE)
        self.assertEqual(r["targets"],{t.instrument:dict(direction=t.direction.value,weight=str(t.weight))
                                       for t in targets})
        self.assertEqual(r["neutral"],sorted(neutral))
        self.assertEqual(r["decisions"],{k:decisions[k] for k in self.payload["market"]["quotes"]})
        self.assertEqual(pack(self.payload),raw)
        return r

    def test_long_short_exit(self):
        r = self.parity()
        self.assertEqual(r["targets"]["AFKS"]["direction"],"LONG")
        self.assertEqual(r["targets"]["GAZP"]["direction"],"SHORT")
        self.assertEqual(r["exit_candidates"],["SBER"])

    def test_hold_borrow_and_news(self):
        self.payload["news"]["watch"] = ["SBER"]
        del self.payload["verified"]["rows"]["GAZP"]["borrow_at"]
        r = self.parity()
        self.assertEqual(r["held_without_target"],["SBER"])
        self.assertNotIn("GAZP",r["targets"])
        self.payload["news"]["watch"].extend(["AFKS","GAZP"])
        self.assertEqual(self.parity()["status"],"blocked")

    def test_gates(self):
        old = "2026-10-01T12:00:00+00:00"
        self.payload["market"]["quotes"]["AFKS"]["at"] = old
        self.assertEqual(self.direct()[2]["AFKS"]["reason"],"market")
        self.assertEqual(evaluate(pack(self.payload),SOURCE)["reason"],"quote_quality")
        del self.payload["verified"]["rows"]["AFKS"]
        self.assertEqual(self.direct()[2]["AFKS"]["reason"],"missing_verified_report")
        self.assertEqual(evaluate(pack(self.payload),SOURCE)["reason"],"incomplete_universe")
        self.payload["verified"]["research_revision"] = 2
        self.assertEqual(evaluate(pack(self.payload),SOURCE)["reason"],"revision_or_missing_verified")

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"input.json"
            path.write_bytes(pack(self.payload))
            cmd = [sys.executable,"-B","-m","portfolio_lab.control",str(path)]
            if SOURCE:
                cmd.extend(["--source",str(SOURCE)])
            self.assertEqual(json.loads(subprocess.check_output(cmd)),self.parity())
            self.assertEqual(evaluate(path.read_bytes(),Path(d))["status"],"blocked")
            self.assertEqual(evaluate(path.read_bytes().replace(b"10000000",b"20000000"))["reason"],"snapshot_hash")
