import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class Lab(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name)/"snapshot"
        self.db = Path(tmp.name)/"lab.db"
        self.s = json.loads(Path(__file__).with_name("synthetic.json").read_text())

    def call(self, error=False):
        self.file.write_text(json.dumps(self.s))
        proc = subprocess.run([sys.executable, "-B", "-m", "portfolio_lab", self.file,
                               "--db", self.db], capture_output=True)
        if error:
            self.assertNotEqual(proc.returncode, 0)
            return
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def advance(self, minute):
        t = f"2025-01-15T10:{minute:02}:00+00:00"
        self.s["as_of"] = self.s["quote"]["at"] = self.s["indices"]["at"] = t

    def test_restart(self):
        a = self.call()
        self.assertEqual(a["models"]["control"]["simulated_delta"], 0)
        self.assertEqual(a["models"]["v2"]["reason"], "uncalibrated")
        self.advance(1)
        self.s["regime"] = "stress"
        self.s["indices"]["IMOEX"] = 110
        del self.s["indices"]["RGBITR"]
        with sqlite3.connect(self.db) as c:
            c.execute("CREATE TRIGGER fail BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'stop'); END")
            self.call(True)
            self.assertEqual(c.execute("select count(*) from events").fetchone()[0], 1)
            c.execute("DROP TRIGGER fail")
        b = self.call()
        self.assertEqual(b, self.call())
        self.assertAlmostEqual(b["benchmarks"]["IMOEX"], .1)
        self.assertIsNone(b["benchmarks"]["RGBITR"])
        rows = b["models"]
        self.assertGreater(rows["control"]["simulated_delta"], rows["defensive"]["simulated_delta"])
        self.assertLess(rows["control"]["net_pnl_rub"], 0)
        self.assertEqual(rows["adaptive"]["target_shares"], 0)
        self.s["fee_bps"] = 7
        self.call(True)
        self.advance(2)
        self.assertLess(self.call()["models"]["adaptive"]["simulated_delta"], 0)

    def test_bad_data(self):
        original = json.dumps(self.s)
        self.call()
        for i, patch in enumerate([
            {"quote": None}, {"api_ok": False}, {"currency": "USD"}, {"fee_bps": None},
            {"unit": "RUB"}, {"direction": "SHORT"}, {"status": "withdrawn"},
            {"status": "revised"}, {"at": "2025-01-15T11:00:00Z"},
            {"at": "2025-01-15T09:00:00Z"}], 1):
            with self.subTest(patch=patch):
                self.s = json.loads(original)
                self.advance(i)
                dest = {"status": self.s["evidence"]["report"], "at": self.s["quote"],
                        "direction": self.s["assessment"]}.get(next(iter(patch)), self.s)
                dest.update(patch)
                row = self.call()["models"]["control"]
                self.assertEqual(row["status"], "blocked")
                self.assertIsNone(row["net_pnl_rub"])
                self.assertEqual(row["simulated_delta"], 0)
