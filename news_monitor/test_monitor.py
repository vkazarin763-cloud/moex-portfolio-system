import unittest
from unittest.mock import patch
import tempfile
import subprocess
import sys
import json
import sqlite3
from .__main__ import scan, demo, digest


class Monitor(unittest.TestCase):
    def setUp(self):
        self.m,self.p,self.t=demo()
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def read(self,cap=20,**kw):
        return scan(self.db,self.m,digest(self.m),lambda *_:dict(self.p,**kw),self.t,cap)

    def test_revision(self):
        self.assertEqual(self.read()["alerts"],3)
        self.assertEqual(self.read()["duplicates"],3)
        row=self.p["items"][0]
        row["title"]="other"
        self.assertEqual(self.read()["status"],"version_conflict")
        row["version"]=2
        self.assertEqual(self.read()["alerts"],1)
        row.update(version=3,deleted=True,symbols=[])
        r=self.read()
        self.assertIn("withdrawn",[x["reason"] for x in r["latest"]])
        self.assertEqual(r["pending"],3)
        self.assertEqual(self.read()["alerts"],0)

    def test_watch(self):
        self.m["assets"][0]["role"]="WATCH"
        r=self.read()
        self.assertTrue(r["shadow_blocked"])
        self.assertEqual(r["latest"][0]["action"],"block_shadow_entry")
        self.assertFalse(r["trade_enabled"])
        self.assertEqual(r["confirmed_events"],0)

    def test_failure(self):
        for change in [dict(status=429),dict(complete=False),dict(next_cursor="more"),
                       dict(symbols=[]),dict(axis="published_at")]:
            r=self.read(**change)
            self.assertEqual((r["alerts"],r["pending"],r["until"]),(0,0,self.m["start"]))
        self.assertEqual(self.read()["alerts"],3)

    def test_missed(self):
        self.read()
        self.t+=5400
        self.m["expires"]=self.t+3600
        self.assertEqual(self.read()["lag_s"],5400)
        self.assertEqual(self.read(window=[self.m["start"],self.t-1800])["lag_s"],1800)
        self.assertEqual(self.read(window=[self.t-5400,self.t],items=[])["lag_s"],0)

    def test_invalid(self):
        self.p["items"][0].update(symbols=[],title="TEST дефолт")
        self.assertEqual(self.read()["status"],"unmapped_material")
        self.p["items"][0].update(received_at=self.t+1)
        self.assertEqual(self.read()["status"],"time")
        with self.assertRaises(ValueError):
            scan(self.db,self.m,"bad",None,self.t)
        self.m["expires"]=self.t-1
        with self.assertRaises(ValueError):
            self.read()

    def test_late(self):
        self.p["items"][0]["published_at"]=self.t-86400
        self.assertEqual(self.read()["alerts"],3)

    def test_budget(self):
        self.assertEqual(self.read(0)["calls"],0)
        self.assertEqual(self.read(1,status=429)["status"],"rate_limit")
        self.assertEqual(self.read(1)["calls"],0)

    def test_deadline(self):
        with patch("time.monotonic",side_effect=[0,0,0,16]):
            self.assertEqual(self.read()["status"],"timeout")

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            cmd=[sys.executable,"-B","-m","news_monitor","--private",d,"--demo"]
            a,b=[json.loads(subprocess.check_output(cmd)) for _ in range(2)]
            self.assertEqual((a["alerts"],b["alerts"],b["pending"]),(3,0,3))
            self.assertEqual(a["latest"][0]["action"],"review_requested")
            self.assertNotIn("TEST",json.dumps(a))

    def test_pinned_cli(self):
        import hashlib
        import time
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            t=int(time.time())-2
            m=dict(self.m,start=t-900,expires=t+3600)
            def save(name,obj):
                raw=json.dumps(obj).encode()
                (root/name).write_bytes(raw)
                return hashlib.sha256(raw).hexdigest()
            pin=save("m",m)
            page=dict(self.p,window=[t-900,t],items=[])
            bp=save("b",dict(at=t,manifest_sha256=pin,pages=[page]))
            cmd=[sys.executable,"-B","-m","news_monitor","--private",root/"db",
                 "--manifest",root/"m","--manifest-pin",pin,"--daily","1",
                 "--batch",root/"b","--batch-pin",bp]
            r=json.loads(subprocess.check_output(cmd))
            self.assertEqual(r["live_coverage"],"unknown")
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,3)
            (root/"m").write_bytes(b"{}")
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)
