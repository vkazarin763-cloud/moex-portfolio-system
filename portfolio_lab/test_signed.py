import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from . import experiment as lab
from .__main__ import run
from .sessions import digest
from .signed import public_scenario
from .test_control import SOURCE


class Signed(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.root/"signed-v5.sqlite"

    def step(self,i,change=None):
        s = lab.short_example(i,SOURCE)
        v = s["control_inputs"]["verified"]
        if change:
            change(s,v["rows"]["GAZP"],v)
        s["control_hash"] = digest(s["control_inputs"])
        return run(json.dumps(s).encode(),self.db,signed=True,
                   exact=lambda s,state:lab.exact_weights(s,state,SOURCE,True))["models"]

    def test_cli_restart(self):
        def cli(i):
            proc = subprocess.run([sys.executable,"-B","-m","portfolio_lab.experiment",
                "--private",self.root,"--short-demo",str(i)],capture_output=True,check=True)
            return json.loads(proc.stdout)
        first = cli(0)
        self.assertEqual(first["journal"],"paper-lab/5")
        self.assertEqual(first["models"]["control"]["risk_cost"]["short_kop"],0)
        second = cli(1)
        for m in ("control","adaptive","defensive"):
            self.assertGreater(second["models"][m]["risk_cost"]["short_kop"],0)
        self.assertEqual(second["models"]["v2"]["reason"],"uncalibrated")
        self.assertTrue(cli(1)["duplicate"])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],2)
        self.assertFalse((self.root/"synthetic-v4.sqlite").exists())

    def test_signed_next_observation(self):
        self.assertEqual(self.step(0)["control"]["targets"]["GAZP"],-60)
        m = self.step(1)["control"]
        self.assertEqual(m["shares"]["GAZP"],-60)
        self.assertEqual(m["shares"]["AFKS"],20)
        self.assertEqual(m["simulated_fills"]["GAZP"]["fee_kop"],1740)
        self.assertEqual(m["simulated_fills"]["AFKS"]["fee_kop"],21)
        risk = m["risk_cost"]
        self.assertEqual(risk["margin_kop"],900900)
        self.assertEqual(risk["short_up20_kop"],-120120)
        self.assertEqual(risk["gross_kop"]-risk["net_kop"],1201200)
        self.assertEqual(risk["borrow_kop"],0)
        self.assertEqual(self.step(2)["control"]["risk_cost"]["borrow_kop"],1)

    def test_dividend_reversal(self):
        self.step(0)
        self.step(1)
        def change(s,r,v):
            r.update(cfo=500,fcf=400,value_12m=140)
            r["primary"].update(cfo=500,fcf=400)
            s["assets"]["GAZP"]["assessment"].update(direction="LONG")
            v["dividends"] = [dict(ticker=k,id=k,verified=True,per_share_kop=100,
                published=lab.demo.AT,entitlement_at="2026-12-20T12:01:15Z",paid_at="2026-12-20T12:03:30Z")
                for k in ("GAZP","AFKS")]
        m = self.step(2,change)["control"]
        self.assertEqual(m["risk_cost"]["pending_kop"],-4000)
        self.assertEqual(m["targets"]["GAZP"],0)
        closed = self.step(3,change)["control"]
        self.assertEqual(closed["shares"]["GAZP"],0)
        self.assertEqual(closed["simulated_fills"]["GAZP"]["fee_kop"],61)
        opened = self.step(4,change)["control"]
        self.assertGreater(opened["shares"]["GAZP"],0)
        self.assertEqual(opened["risk_cost"]["dividends_kop"],-4000)
        self.assertEqual(self.step(5,change)["control"]["risk_cost"]["dividends_kop"],-4000)
        def revised(s,r,v):
            change(s,r,v)
            v["dividends"][0]["per_share_kop"] = 500
        self.assertEqual(self.step(6,revised)["control"]["reason"],"dividend_revision")

    def test_coverage(self):
        self.step(0)
        for i,(change,reason) in enumerate([
            (lambda s,r,v:r.pop("borrow_qty"),"loan_locked"),
            (lambda s,r,v:r.update(borrow_at="2026-12-19T00:00:00Z"),"stale_loan"),
            (lambda s,r,v:r["loan"].update(until=lab.demo.AT),"loan_expired"),
            (lambda s,r,v:r["loan"].update(source="public"),"loan_locked"),
            (lambda s,r,v:r.update(borrow_qty=0),"locate_unavailable"),
            (lambda s,r,v:v.update(dividends_complete=False),"dividend_gap"),
            (lambda s,r,v:s["assets"]["GAZP"]["quote"].update(at="2026-12-20T11:00:00Z"),
             "stale_or_future_quote")],1):
            m = self.step(i,change)["control"]
            self.assertEqual(m["reason"],reason)
            self.assertFalse(m["shares"])
        self.assertEqual(self.step(8)["control"]["shares"],{})

    def test_margin(self):
        def margin(s,r,v):
            r["loan"]["short_risk_bps"] = 2000000
        self.step(0,margin)
        m = self.step(1,margin)["control"]
        self.assertEqual(m["shares"]["GAZP"],0)
        self.assertTrue(m["risk_cost"]["limited"])
        self.assertGreaterEqual(m["risk_cost"]["free_kop"],0)
        info = public_scenario()
        self.assertEqual(info["knur_short_risk_bps"],{"MRKV":21121})
        self.assertFalse(info["verified"])
        self.assertEqual(info["admitted"],0)

    def test_recall_and_partial_cover(self):
        self.step(0)
        self.step(1)
        def recall(s,r,v):
            r.update(shortable=False,borrow_qty=0)
            s["assets"]["GAZP"]["quote"]["depth_lots"] = 2
        self.assertEqual(self.step(2,recall)["control"]["targets"]["GAZP"],0)
        self.assertEqual(self.step(3,recall)["control"]["shares"]["GAZP"],-40)
        self.assertEqual(self.step(4,recall)["control"]["shares"]["GAZP"],-20)
        self.assertEqual(self.step(5,recall)["control"]["shares"]["GAZP"],0)

    def test_act365_next_session(self):
        def calendar(s,r,v):
            s["calendar"]["days"]["2026-12-21"]=["2026-12-21T11:00:00Z","2026-12-21T13:00:00Z"]
        self.step(0,calendar)
        self.step(1,calendar)
        def tomorrow(s,r,v):
            changed = json.loads(json.dumps(s).replace("2026-12-20","2026-12-21"))
            s.update(changed)
            s["calendar"]["days"]["2026-12-20"]=["2026-12-20T11:00:00Z","2026-12-20T13:00:00Z"]
            loan = s["control_inputs"]["verified"]["rows"]["GAZP"]["loan"]
            loan["from"] = lab.demo.AT
            t = s["tariff"]
            t["hash"] = digest({k:v for k,v in t.items() if k not in ("hash","verified")})
        row = self.step(1,tomorrow)["control"]
        self.assertEqual(row["risk_cost"]["borrow_kop"],214)
        self.assertEqual(row["simulated_fills"],{})
        self.assertEqual(row["shares"]["GAZP"],-60)

    def test_no_duration_extension_or_retro_fill(self):
        self.step(0)
        def ends(s,r,v):
            r["loan"]["until"]="2026-12-20T12:01:30Z"
        row = self.step(1,ends)["control"]
        self.assertEqual(row["shares"]["GAZP"],0)
        self.assertEqual(row["targets"]["GAZP"],0)
        self.assertEqual(self.step(2,ends)["control"]["reason"],"loan_expired")

    def test_legacy_database_refused(self):
        with sqlite3.connect(self.db) as db:
            db.execute("PRAGMA user_version=4")
            db.execute("CREATE TABLE legacy(x)")
        with self.assertRaisesRegex(ValueError,"legacy"):
            self.step(0)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],4)
