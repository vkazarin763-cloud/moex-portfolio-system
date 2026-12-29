import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from .dividends import START, append, evaluate, fill, fixture, time_at


def advance(x,day):
    x["at"]=x["mark"]["at"]=time_at(day,21)
    return x


def payment(x,n,day=29):
    advance(x,day)
    x["payments"].append(dict(id=str(day),event=x["event"]["id"],confirmed=True,
                              at=time_at(day,15),known_at=time_at(day,16),
                              signed_kop=n,currency="RUB"))
    return x


class Dividend(unittest.TestCase):
    def setUp(self):
        self.x=fixture("FIXR",1000)
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def test_gross_gap_cash(self):
        r=evaluate(self.x)
        self.assertEqual((r["gross"],r["receivable"],r["paid"]),(10000,8700,0))
        self.assertEqual(r["cash"],START-1000010)
        self.assertEqual(r["equity"],START-10-1300)
        self.assertEqual(evaluate(fixture("OZPH",10))["gross"],510)

    def test_cutoff_weekend_reversal(self):
        for symbol,day,expected in [("FIXR",25,-1000),("FIXR",26,1000),
                                    ("FIXR",28,1000),("OZPH",27,-1000),
                                    ("OZPH",28,-1000),("OZPH",29,1000)]:
            x=fixture(symbol,1000)
            sale=fill(2,day,-2000,symbol)
            if sale["settles"]>x["at"]:
                del sale["settled_at"]
            x["fills"].append(sale)
            x["fill_count"]=2
            r=evaluate(x)
            self.assertEqual((r["settled"],r["held"],r["fees"]),(expected,-1000,20))

    def test_late_purchase(self):
        self.x["fills"]=[fill(1,28,100)]
        del self.x["fills"][0]["settled_at"]
        self.assertEqual(evaluate(self.x)["gross"],0)

    def test_short_debit(self):
        x=fixture("FIXR",-100)
        a=evaluate(x)
        self.assertEqual(a["payable"],1000)
        b=evaluate(payment(x,-1000))
        self.assertEqual(a["equity"],b["equity"])
        self.assertEqual(a["dividend_adjusted_cash"],b["dividend_adjusted_cash"])
        self.assertEqual(b["cash"],a["cash"]-1000)

    def test_payment_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"db"
            a,_=append(self.db,self.x)
            with sqlite3.connect(path) as db:
                append(db,self.x)
                b,_=append(db,payment(self.x,4000))
            db.close()
            with sqlite3.connect(path) as db:
                self.assertEqual(append(db,self.x),(b,True))
                c,_=append(db,payment(self.x,4700,30))
                self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],3)
            db.close()
        self.assertEqual((b["receivable"],c["receivable"]),(4700,0))
        self.assertEqual(a["equity"],b["equity"])
        self.assertEqual(a["equity"],c["equity"])

    def test_duplicate_or_unproven_payment(self):
        for change in (dict(confirmed=False),dict(currency="USD"),dict(signed_kop=8701),
                       dict(signed_kop=-1),dict(known_at=time_at(30))):
            x=payment(fixture("FIXR",1000),4000)
            x["payments"][0].update(change)
            with self.assertRaises(ValueError):
                evaluate(x)
        payment(self.x,3000)
        payment(self.x,3000)
        with self.assertRaisesRegex(ValueError,"payment_id"):
            evaluate(self.x)

    def test_source_approval_and_timing(self):
        for change in (dict(known_at=time_at(28)),dict(published=time_at(30)),
                       dict(decision="recommendation"),dict(sha256=""),dict(kind="split"),
                       dict(kind="rights"),dict(kind="merger"),dict(kop=True),
                       dict(identity=["other","SYNTH","RUB"]),dict(record=time_at(29))):
            x=fixture("FIXR",1000)
            x["event"].update(change)
            with self.assertRaises(ValueError):
                evaluate(x)

    def test_incomplete(self):
        for change in (dict(calendar=[]),dict(history="unknown"),dict(fills=[]),
                       dict(policy=None),dict(synthetic=False)):
            with self.assertRaises(ValueError):
                evaluate(dict(self.x,**change))
        for change in (dict(seq=2),dict(trading=25),dict(at=time_at(23)),
                       dict(qty=10**18),dict(settled_at=None),dict(price=float("inf"))):
            with self.assertRaises(ValueError):
                evaluate(dict(self.x,fills=[dict(self.x["fills"][0],**change)]))

    def test_raw_only(self):
        for change in (dict(basis="adjusted"),dict(basis="total_return"),dict(basis="limit"),
                       dict(at=time_at(27)),dict(identity=["TEST-FIXR","SYNTH","USD"])):
            with self.assertRaises(ValueError):
                evaluate(dict(self.x,mark=dict(self.x["mark"],**change)))

    def test_revision(self):
        append(self.db,self.x)
        advance(self.x,29)
        self.x["event"]["revision"]=2
        with self.assertRaisesRegex(ValueError,"revision_review"):
            append(self.db,self.x)
        self.x["event"]["revision"]=1
        self.x["fills"][0]["qty"]=1
        with self.assertRaisesRegex(ValueError,"rewritten_history"):
            append(self.db,self.x)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0],1)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            cmd=[sys.executable,"-B","-m","portfolio_lab.dividends","--demo","--private",d]
            a,b=[json.loads(subprocess.check_output(cmd)) for _ in range(2)]
            self.assertFalse(a["duplicate"])
            self.assertTrue(b["duplicate"])
            self.assertIsNone(a["real_entitlement"])
            self.assertEqual(b["scenario_paid_kop"],0)
            self.assertFalse((Path(d)/"signed-v5.sqlite").exists())
