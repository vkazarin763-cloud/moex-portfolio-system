import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from . import corporate as c, experiment as lab
from .test_control import SOURCE
from .sessions import digest


def packet(day,i):
    s=json.loads(json.dumps(lab.short_example(i,SOURCE)).replace("2026-12-20",f"2026-12-{day}"))
    s["calendar"]["days"]={d:[d+"T11:00:00Z",d+"T13:00:00Z"] for d in c.TRADE}
    t=s["tariff"]
    t["hash"]=digest({k:v for k,v in t.items() if k not in ("hash","verified")})
    for a in s["assets"].values():
        a["quote"]["basis"]="raw"
    rows=s["control_inputs"]["verified"]["rows"]
    rows["GAZP"]["loan"].update(units=c.UNITS,**{"from":lab.demo.AT})
    rows["GAZP"]["recall"]=False
    s["corporate"]=dict(trade=c.TRADE,due=c.DUE,policy="synthetic_long13_short100",
        events={k:dict(id=k+"-fixture-1",isin=rows[k]["isin"],record=c.RECORD,
                 revision=1,approved=True,kop=100,known="2026-12-20T11:00:00+00:00") for k in c.SYMBOLS},
        books={m:dict(settled=[],payments={k:[] for k in c.SYMBOLS}) for m in c.MODELS})
    s["control_hash"]=digest(s["control_inputs"])
    return s


class Joint(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db=self.root/"signed-v6.sqlite"

    def cli(self,s,code=0):
        path=self.root/"packet"
        path.write_text(json.dumps(s))
        p=subprocess.run([sys.executable,"-B","-m","portfolio_lab.experiment",
            "--private",self.root,"--joint-synthetic",path],capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stdout[:400]+p.stderr[:150])
        return json.loads(p.stdout)

    def last(self):
        with sqlite3.connect(self.db) as db:
            return list(map(json.loads,db.execute("select state,report from events order by t desc limit 1").fetchone()))

    def opened(self):
        self.cli(packet(20,0))
        self.cli(packet(20,1))
        state,_=self.last()
        books=packet(22,0)["corporate"]["books"]
        for m in books:
            fs=state[m][5]["deliveries"]
            self.assertTrue(fs)
            self.assertTrue(all(f["due"]==c.DUE["2026-12-21"] for f in fs))
            books[m]["settled"]=[digest(f) for f in fs]
        return books

    def test_joint(self):
        books=self.opened()
        self.cli(packet(21,0))
        self.cli(packet(22,0),3)
        for i in (1,2,3):
            s=packet(22,i)
            s["corporate"]["books"]=books
            if i>1:
                books["control"]["payments"]["GAZP"].append(dict(confirmed=True,id=str(i),
                    event="GAZP-fixture-1",at=s["as_of"],known_at=s["as_of"],currency="RUB",
                    signed_kop=-3000))
            self.cli(s)
            self.assertTrue(self.cli(s)["duplicate"])
            st,report=self.last()
            r=report["models"]["control"]["risk_cost"]
            self.assertEqual(r["payable_kop"],6000-(i-1)*3000)
            self.assertEqual(r["receivable_kop"],1740)
            self.assertGreater(r["borrow_kop"],0)
            self.assertGreater(r["stress_extra_kop"],0)
            self.assertEqual(st["control"][0]+r["net_kop"]+r["pending_kop"]-r["close_fee_kop"],
                lab.START+round(report["models"]["control"]["net_pnl_rub"]*100))
        books["control"]["payments"]["GAZP"].pop()
        s=packet(22,4)
        s["corporate"]["books"]=books
        self.cli(s,3)

    def test_recall_gap(self):
        self.opened()
        s=packet(20,2)
        s["assets"]["GAZP"].pop("quote")
        s["control_inputs"]["verified"]["rows"]["GAZP"]["recall"]=True
        self.cli(s,3)
        self.assertEqual(self.cli(packet(20,3),3)["models"]["control"]["reason"],"loan_review")
        self.assertEqual(self.last()[0]["control"][1]["GAZP"],-60)

    def test_bad_data(self):
        for i in range(5):
            s=packet(20,i)
            x=s["corporate"]
            v=s["control_inputs"]["verified"]
            if i==0:
                s["assets"]["GAZP"]["quote"]["basis"]="adjusted"
            if i==1:
                x["due"]={}
            if i==2:
                v["dividends"]=[{}]
            if i==3:
                v["rows"]["GAZP"]["loan"].pop("units")
            if i==4:
                x["events"]["GAZP"]["revision"]=2
            s["control_hash"]=digest(s["control_inputs"])
            self.cli(s,3)

    def test_changed_rate_before_fill(self):
        self.cli(packet(20,0))
        s=packet(20,1)
        s["control_inputs"]["verified"]["rows"]["GAZP"]["borrow_apr"]="0.15"
        s["control_hash"]=digest(s["control_inputs"])
        self.assertEqual(self.cli(s,3)["models"]["control"]["reason"],"loan_review")
        self.assertFalse(self.last()[0]["control"][1])

    def test_revision(self):
        self.opened()
        s=packet(20,2)
        s["corporate"]["events"]["GAZP"]["revision"]=2
        self.cli(s,3)
        self.assertEqual(self.cli(packet(20,3),3)["models"]["control"]["reason"],"revision_review")
