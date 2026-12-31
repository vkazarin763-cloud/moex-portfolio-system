import datetime as dt
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import jan4 as g


class Offline(unittest.TestCase):
    def setUp(self):
        t = self.t = int(dt.datetime.fromisoformat("2027-01-04T21:30:00+03:00").timestamp())
        self.cal = dict(day="2027-01-04",board="TQBR",segment="continuous",
                        start=t-100,end=t+100,known_at=t-60,source_at=t-60)
        a = dict(name="current-market-cycle",run_id=12,id=9,expired=False,
                 digest="sha256:"+"a"*64,created_at=t-50)
        r = self.run_row = dict(repository=g.REPO,head_repository=g.REPO,path=g.PATH,
            head_branch="main",event="schedule",run_number=3,run_attempt=1,id=12,
            status="completed",conclusion="success",created_at=t-120,updated_at=t-40,
            artifacts=[a],producer_pin=g.PRODUCER)
        self.p = dict(complete=True,runs=[r],download_sha256="a"*64,
                      engine_pin=g.ENGINE,source_at=t-90,payload_complete=True)
        self.data = dict(producer=self.p,ticker="TEST",
            quote=dict(board="TQBR",symbol="TEST@MISX",type="EQUITIES",currency="RUB",
                identity_match=True,tradable=True,nonqual=True,lot=10,bid=100,ask=101,
                tick=1,bid_units=10,ask_units=20,bid_at=t-3,ask_at=t-2,known=t),
            news=dict(symbol="TEST@MISX",complete=True,status="clear",start=t-259200,end=t,known=t),
            account=dict(id="mock",asof=t,known=t,positions=[],complete=True))

    def check(self,reason,pin="mock"):
        out = g.inspect(self.data,self.t,self.cal,pin)
        self.assertEqual(out["reason"],reason)
        self.assertFalse(any(out[k] for k in ("calls","draft","paper","analysis","summary_sent")))
        self.assertNotIn("mock",str(out))

    def test_closed(self):
        for day in ("2026-12-31","2027-01-01","2027-01-02","2027-01-03"):
            t = int(dt.datetime.fromisoformat(day+"T12:00:00+03:00").timestamp())
            out = g.inspect(dict(report=dict(complete=True,published=t-500000,known=t)),t,self.cal)
            self.assertEqual((out["market"],out["report"],out["calls"]),("CLOSED","AVAILABLE_FOR_REVIEW",0))
        self.cal = None
        self.check("UNKNOWN")

    def test_no_fallback(self):
        newer = dict(self.run_row,id=13,run_number=4,created_at=self.t-5)
        self.p["runs"].append(newer)
        for status,end in [("completed","failure"),("in_progress",None),("queued",None)]:
            newer.update(status=status,conclusion=end)
            self.check("latest_not_success")
            self.p["runs"].reverse()

    def test_duplicate(self):
        self.run_row["artifacts"] *= 2
        self.check("artifact_count")
        self.run_row["run_attempt"] = 2
        self.check("attempt_or_pin")

    def test_age(self):
        self.p["source_at"] = self.t-21601
        self.run_row["created_at"] = self.t-22000
        self.check("stale_or_partial")

    def test_account(self):
        self.check("account",None)
        self.check("account","different")
        del self.data["account"]["positions"]
        self.check("positions_unknown")

    def test_sources(self):
        self.data["news"]["end"] -= 301
        self.check("news")
        self.data["quote"]["bid_at"] += 4
        self.check("quote")
        self.data["quote"]["identity_match"] = None
        self.check("identity_or_access")

    def test_restart(self):
        with tempfile.TemporaryDirectory() as root:
            for kind in ("analysis","summary"):
                for expected in ("claimed_offline","duplicate"):
                    out=g.rehearsal(self.data,self.t,self.cal,"mock",root,kind)
                    self.assertEqual(out["marker"],expected)
                    self.assertEqual(out["status"],"BLOCKED")
            self.assertEqual(len(os.listdir(root)),2)

    def test_cli(self):
        p=subprocess.run([sys.executable,"-B",str(Path(g.__file__))],capture_output=True)
        self.assertEqual(p.returncode,2)
        self.assertIn(b'"status": "BLOCKED"',p.stdout)
        self.assertFalse(p.stderr)
