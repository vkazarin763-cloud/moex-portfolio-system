import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from .experiment import example
from .test_control import SOURCE
from . import test_observe
from .observe import latest, Blocked
from .sessions import digest


class Experiment(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def step(self,s):
        path = self.root/"input.json"
        path.write_text(json.dumps(s))
        proc = subprocess.run([sys.executable,"-B","-m","portfolio_lab.experiment",
            "--private",self.root,"--synthetic",path],capture_output=True)
        report = json.loads(proc.stdout)
        self.assertEqual(proc.returncode,{"synthetic_only":0,"error":1,"blocked":3}[report["status"]])
        return report

    def test_restart_and_rollback(self):
        initial = self.step(example(0,SOURCE))
        self.assertEqual(initial["status"],"synthetic_only")
        with sqlite3.connect(self.root/"synthetic-v4.sqlite") as db:
            db.execute("CREATE TRIGGER stop BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'stop'); END")
            self.assertEqual(self.step(example(1,SOURCE))["status"],"error")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0],1)
            db.execute("DROP TRIGGER stop")
        r = self.step(example(1,SOURCE))
        self.assertEqual(r["models"]["control"]["net_pnl_rub"],-44.03)
        self.assertIsNone(r["models"]["v2"]["risk_cost"])
        self.assertNotIn("AFKS",json.dumps(r))
        again = self.step(example(1,SOURCE))
        self.assertTrue(again["duplicate"])
        self.assertEqual(r["models"],again["models"])
        final = self.step(example(2,SOURCE))
        self.assertEqual(final["models"]["adaptive"]["risk_cost"]["gross_kop"],0)
        self.assertGreater(final["models"]["control"]["risk_cost"]["gross_kop"],0)

    def test_exact_neutral_does_not_fall_back(self):
        s = example(0,SOURCE)
        s["control_inputs"]["verified"]["rows"]["AFKS"]["value_12m"] = 100
        s["control_hash"] = digest(s["control_inputs"])
        self.assertEqual(self.step(s)["status"],"synthetic_only")
        models = self.step(example(1,SOURCE))["models"]
        self.assertEqual(models["control"]["risk_cost"]["gross_kop"],1800000)
        self.assertEqual(models["adaptive"]["risk_cost"]["gross_kop"],2000000)

    def test_global_block(self):
        for i in range(3):
            s = example(i,SOURCE)
            if i == 0:
                s["api_ok"] = False
            elif i == 1:
                del s["control_inputs"]["verified"]["rows"]["AFKS"]
            else:
                s["control_inputs"]["verified"]["rows"]["SBER"]["approved"] = False
            s["control_hash"] = digest(s["control_inputs"])
            r = self.step(s)
            self.assertEqual(r["status"],"blocked")
            self.assertTrue(all(m["net_pnl_rub"] is None for m in r["models"].values()))

    def test_artifact_once(self):
        f = test_observe.Observe()
        f.setUp()
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE seen(sha TEXT PRIMARY KEY)")
            latest(f.fetch,f.now,["AAA"],{},db)
            with self.assertRaisesRegex(Blocked,"duplicate_artifact"):
                latest(f.fetch,f.now,["AAA"],{},db)
            self.assertEqual(len(f.paths),5)
