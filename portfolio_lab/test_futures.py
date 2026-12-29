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
    t=f.EPOCH+(day-1)*86400+i*60
    stock=dict(at=datetime.fromtimestamp(t,timezone.utc).isoformat(),reason="signed_synthetic",
               cash_rub=(f.START-net)/100,net_pnl_rub=0,risk_cost=dict(net_kop=net,gross_kop=abs(net),
               free_kop=min(free,f.START-max(net,0)),short_kop=max(-net,0),
               close_fee_kop=0,margin_kop=0,pending_kop=0,margin_breach=False,sector_breach=False))
    return dict(timetable=f.TIMETABLE,stock=stock,at=t,day=day,session_open=True,factor="TEST_INDEX",
                quotes=[f.Quote(c,t,1000,1002) for c in codes],**kw)


def opened(net=500000):
    b,_=f.transition(f.initial(),event(0,net))
    return f.transition(b,event(1,net))[0]


def clearing(e,final=False):
    e["clearing"]=dict(f.expected("TESTA",f.SLOTS[e["day"]-1]),
                       price=998,final=final,settlement_fee=20 if final else 0)
    return e


class Futures(unittest.TestCase):
    def test_signed_round_trip(self):
        for net,side in ((500000,-1),(-500000,1)):
            b=opened(net)
            self.assertEqual(b["pos"]["side"],side)
            self.assertEqual(b["fees"],95 if side<0 else 15)
            e=event(2,net,exit=True)
            _,before=f.transition(b,e)
            b,after=f.transition(b,clearing(event(3,net,exit=True)))
            self.assertEqual(before["nav"],after["nav"])
            self.assertEqual(after["vm"],0 if side<0 else -600)
            self.assertEqual(after["margin"],40000 if side<0 else 30000)
            b,end=f.transition(b,event(4,net))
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
        e=clearing(event(3,codes=("TESTC",)))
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
        for day in range(1,11):
            b,r=f.transition(b,clearing(event(3,day=day,codes=())))
        e=event(3,day=11,codes=())
        self.assertEqual(f.transition(b,e)[1]["reason"],"settlement_missing")
        self.assertIsNone(f.transition(b,clearing(e))[1]["nav"])
        b,r=f.transition(b,clearing(e,True))
        self.assertIsNone(b["pos"])
        self.assertEqual(r["nav"],f.START-115)

    def test_journal(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        for i in range(2):
            f.record(db,event(i))
        e=clearing(event(3))
        self.assertEqual(f.record(db,e),f.record(db,e))
        self.assertEqual(f.record(db,event(3))["reason"],"history_conflict")
        self.assertIsNone(f.record(db,event(4))["nav"])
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
            self.assertEqual(first["timetable"],f.TIMETABLE)
            self.assertEqual(first["usd_stress_only"]["vm"],-96)
            with sqlite3.connect(Path(d)/"mixed-v2.sqlite") as db:
                changed=json.loads(db.execute("SELECT payload FROM mixed ORDER BY at LIMIT 1").fetchone()[0])
                changed["quotes"]=[f.Quote(**q) for q in changed["quotes"]]
                changed["evidence"]="conflict"
                self.assertIsNone(f.record(db,changed)["nav"])
            proc=subprocess.run(cmd,capture_output=True)
            self.assertEqual(proc.returncode,3)
            self.assertTrue(all(r["nav"] is None for r in json.loads(proc.stdout)["steps"]))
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

    def test_missing_next_session_persistent(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"journal"
            with sqlite3.connect(path) as db:
                for i in (0,1):
                    f.record(db,event(i))
                gap=event(0,day=2,exit=True)
                r=f.record(db,gap)
                self.assertIsNone(r["nav"])
                self.assertEqual(r["reason"],"clearing_missing")
                self.assertFalse(r["drawdown_complete"])
            db.close()
            with sqlite3.connect(path) as db:
                self.assertEqual(f.record(db,gap),r)
                self.assertEqual(f.record(db,event(1,day=2,codes=("TESTC",))),r)
                self.assertEqual(f.record(db,clearing(event(3,day=2))),r)
                self.assertEqual(f.record(db,clearing(event(3)))["reason"],"history_conflict")
            db.close()

    def test_bad_receipts(self):
        old=opened()
        for key,value in (("known_at",event(3)["at"]+1),("published_at",1),("revision",2),
                          ("price",999),("source","quote"),("code","TESTC"),("id","different"),
                          ("settlement_session",1),("trading_session",2),("final",True)):
            with self.subTest(key=key):
                e=clearing(event(3))
                e["clearing"][key]=value
                b,r=f.transition(old,e)
                self.assertIsNone(r["nav"])
                self.assertEqual((b["vm"],b["pos"]),(0,old["pos"]))
        for e in (clearing(event(2)),clearing(event(4)),dict(event(2),timetable="removed"),
                  dict(event(2),day=2),dict(event(3),clearing=[])):
            self.assertIsNone(f.transition(old,e)[1]["nav"])

    def test_vm_conservation_and_duplicate_id(self):
        b=opened()
        e=clearing(event(3))
        e["clearing"]["price"]=990
        b,r=f.transition(b,e)
        self.assertEqual((r["vm"],r["residual"]),(800,-1400))
        self.assertEqual(r["cash"],9500000+800-95)
        self.assertEqual(r["nav"],f.START-600-95-15)
        duplicate=dict(event(4),clearing=e["clearing"])
        locked,row=f.transition(b,duplicate)
        self.assertEqual(locked["vm"],800)
        self.assertIsNone(row["nav"])
        e=clearing(event(3,day=2))
        e["clearing"]["price"]=994
        _,r=f.transition(b,e)
        self.assertEqual((r["vm"],r["residual"]),(400,-1000))

    def test_unpriced_clear_no_auto_exit(self):
        b,r=f.transition(opened(),clearing(event(3,codes=())))
        self.assertIsNone(r["nav"])
        self.assertIsNone(b["plan"])
        self.assertEqual(f.transition(b,event(4))[1]["action"],"hold")

    def test_fx_scope_and_rounding(self):
        fx=dict(source="fixture",at=98,known_at=99,unit="kop/USD",rate=9550)
        for side in (-1,1):
            r=f.usd_scenario(side,99990,100000,30000,fx,100)
            self.assertEqual(r["vm"],side*96)
            self.assertEqual(r["adverse_vm"],105050)
            self.assertEqual(r["reserve"],165050)
            self.assertFalse(r["eligible"])
        for bad in (None,dict(fx,known_at=101),dict(fx,at=69),dict(fx,at=100),
                    dict(fx,rate=0),dict(fx,rate=9.5),dict(fx,unit="USD/RUB")):
            with self.assertRaises(ValueError):
                f.usd_scenario(1,100,110,20,bad,100)
