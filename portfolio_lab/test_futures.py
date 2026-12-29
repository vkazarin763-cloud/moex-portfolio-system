from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from . import futures as f


def event(i, net=500000, day=1, codes=("TESTA",), free=6000000, **kw):
    t=1800000000+day*86400+i*60
    stock=dict(at=datetime.fromtimestamp(t,timezone.utc).isoformat(),reason="signed_synthetic",
               cash_rub=(f.START-net)/100,net_pnl_rub=0,risk_cost=dict(net_kop=net,gross_kop=abs(net),
               free_kop=min(free,f.START-max(net,0)),short_kop=max(-net,0),
               close_fee_kop=0,margin_kop=0,pending_kop=0,margin_breach=False,sector_breach=False))
    return dict(stock=stock,at=t,day=day,session_open=True,factor="TEST_INDEX",
                quotes=[f.Quote(c,t,1000,1002) for c in codes],**kw)


def opened(net=500000):
    b,_=f.transition(f.initial(),event(0,net))
    return f.transition(b,event(1,net))[0]


def clearing(e,final=False):
    e["clearing"]=dict(source="fixture_clearing",at=e["at"],code="TESTA",
                       price=998,final=final,settlement_fee=20)
    return e


class Futures(unittest.TestCase):
    def test_signed_round_trip(self):
        for net,side in ((500000,-1),(-500000,1)):
            b=opened(net)
            self.assertEqual(b["pos"]["side"],side)
            self.assertEqual(b["fees"],95 if side<0 else 15)
            e=event(2,net,exit=True)
            _,before=f.transition(b,e)
            b,after=f.transition(b,clearing(e))
            self.assertEqual(before["nav"],after["nav"])
            self.assertEqual(after["vm"],0 if side<0 else -600)
            self.assertEqual(after["margin"],40000 if side<0 else 30000)
            b,end=f.transition(b,event(3,net))
            self.assertIsNone(b["pos"])
            self.assertEqual(end["nav"],after["nav"])
            self.assertEqual(end["nav"],f.START-600-end["fees"])

    def test_prefer_small_fallback(self):
        for change,expected in (({}, "TESTA"),({"at":1},"TESTB"),({"depth_bid":0},"TESTB")):
            e=event(0,codes=("TESTB","TESTA"))
            e["quotes"][1]=replace(e["quotes"][1],**change)
            b,_=f.transition(f.initial(),e)
            self.assertEqual(b["plan"]["code"],expected)

    def test_bad_contract(self):
        q=event(0)["quotes"][0]
        for change in (dict(code="MMH7"),dict(currency="USD"),dict(depth_unit="shares"),
                       dict(permission=None),dict(exchange_fee=None),dict(depth_ask=.5),
                       dict(bid=1001),dict(ask=999),dict(at=q.at+1),dict(bid=float("inf")),
                       dict(source="delayed"),dict(tradable=False)):
            self.assertTrue(f.check(replace(q,**change),q.at))

    def test_limits(self):
        for e in (event(0,free=1500000),event(0,net=9900000),event(0,net=0),event(0,day=8)):
            self.assertIsNone(f.transition(f.initial(),e)[0]["plan"])
        e=event(0)
        e["quotes"][0]=replace(e["quotes"][0],ask=20002,bid=20000)
        self.assertIn("single",f.transition(f.initial(),e)[1]["rejected"].values())

    def test_shock_and_failed_exit(self):
        e=event(2)
        e["quotes"][0]=replace(e["quotes"][0],broker_short=4000000)
        b,r=f.transition(opened(),e)
        self.assertEqual(r["status"],"urgent")
        self.assertGreater(r["deficit"],0)
        e=event(3,codes=("TESTC",))
        e["session_open"]=False
        b,r=f.transition(b,e)
        self.assertIsNone(r["nav"])
        self.assertEqual(b["pos"]["code"],"TESTA")
        b,r=f.transition(b,event(4,codes=("TESTA","TESTC")))
        self.assertIsNone(b["pos"])
        self.assertEqual(r["action"],"closed")
        for i in (5,6):
            b,r=f.transition(b,event(i,codes=("TESTC",)))
        self.assertEqual(b["pos"]["code"],"TESTC")
        self.assertEqual(b["fees"],205)

    def test_expiry(self):
        b=opened()
        for day in range(2,11):
            b,r=f.transition(b,event(1,day=day,codes=()))
        e=event(1,day=11,codes=())
        self.assertEqual(f.transition(b,e)[1]["reason"],"settlement_missing")
        with self.assertRaises(ValueError):
            f.transition(b,clearing(e))
        b,r=f.transition(b,clearing(e,True))
        self.assertIsNone(b["pos"])
        self.assertEqual(r["nav"],f.START-115)

    def test_journal(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        for i in range(2):
            f.record(db,event(i))
        e=clearing(event(2))
        self.assertEqual(f.record(db,e),f.record(db,e))
        with self.assertRaises(ValueError):
            f.record(db,event(2))
        with self.assertRaises(ValueError):
            f.record(db,clearing(event(3),True))
        self.assertEqual(db.execute("select count(*) from mixed").fetchone()[0],3)
        db.execute("update mixed set chain='bad'")
        db.commit()
        with self.assertRaises(ValueError):
            f.record(db,event(4))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            cmd=[sys.executable,"-B","-m","portfolio_lab.experiment","--private",d,"--futures-demo"]
            first,second=[json.loads(subprocess.check_output(cmd)) for _ in range(2)]
            self.assertEqual(first["steps"],second["steps"])
            self.assertEqual(first["steps"][1]["nav"],first["steps"][1]["stock_nav"])
            self.assertEqual(first["steps"][-1]["action"],"closed")
            self.assertFalse(first["trade_enabled"])
            self.assertFalse((Path(d)/"signed-v5.sqlite").exists())

    def test_drift_and_gap(self):
        b=opened()
        _,r=f.transition(b,event(2,net=-500000))
        self.assertIn("hedge_drift",r["breaches"])
        e=event(2)
        e["quotes"][0]=replace(e["quotes"][0],bid=110000,ask=110002)
        b,r=f.transition(b,e)
        self.assertLess(r["nav"],0)
        self.assertGreater(r["deficit"],0)
        self.assertEqual(b["plan"],"close")
        self.assertIsNotNone(b["pos"])

    def test_reserved_cash_not_reusable(self):
        e=event(0)
        e["stock"]["risk_cost"]["margin_kop"]=5000000
        with self.assertRaisesRegex(ValueError,"stock_reconciliation"):
            f.transition(f.initial(),e)

    def test_duplicate_and_expired_plan(self):
        with self.assertRaises(ValueError):
            f.transition(f.initial(),event(0,codes=("TESTA","TESTA")))
        b,_=f.transition(f.initial(),event(0))
        b,r=f.transition(b,event(6))
        self.assertIsNone(b["pos"])
        self.assertEqual(r["action"],"planned")
