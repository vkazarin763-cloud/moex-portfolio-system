import json
import os
from datetime import date, timedelta
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import requests

from .experiment import example, synthetic
from .control import evaluate
from .synthetic_control import fixture, pack
from .control import planner
from .test_control import SOURCE
from .observe import observe
from .sessions import digest


class Release(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, directory, *args):
        p = subprocess.run([sys.executable,"-B","-m","portfolio_lab.experiment",
                            "--private",directory,*args],capture_output=True,
                           env={**os.environ,"GH_TOKEN":"","GITHUB_TOKEN":""})
        self.assertFalse(p.stderr)
        return p.returncode,json.loads(p.stdout)

    def test_unsafe_paths(self):
        folder = self.root/"lab"
        folder.mkdir(mode=0o755)
        folder.chmod(0o755)
        self.assertEqual(self.cli(folder,"--demo","0")[0],1)
        self.assertFalse(list(folder.iterdir()))
        folder.chmod(0o700)
        link = self.root/"link"
        link.symlink_to(folder)
        self.assertEqual(self.cli(link,"--demo","0")[0],1)
        target = self.root/"target"
        for name in ("observations.sqlite","synthetic-v4.sqlite","synthetic-v4.sqlite-wal"):
            path = folder/name
            path.symlink_to(target)
            self.assertEqual(self.cli(folder,"--demo","0")[0],1)
            self.assertFalse(target.exists())
            path.unlink()

    def test_deferred(self):
        cal = self.root/"closed.json"
        cal.write_text(json.dumps(dict(source="https://www.moex.com/n105719",
            days={"2025-01-01":None})))
        code,r = self.cli(self.root/"reports","--calendar",cal,"--observe","AAA")
        self.assertEqual(code,3)
        self.assertEqual(r["market"],"outside_calendar")
        self.assertEqual(r["resources"],dict(github_attempts=0,moex_reads=0))
        self.assertEqual(r["queue"]["auth_unavailable"],1)

    def test_retry_budget(self):
        with patch.dict(os.environ,GH_TOKEN="fixture"), patch("portfolio_lab.observe.read",
                side_effect=requests.Timeout("private")) as read, patch("portfolio_lab.observe.time.sleep") as pause:
            r = observe(["AAA"])
            self.assertEqual(read.call_count,2)
            pause.assert_called_once_with(.25)
            self.assertNotIn("private",json.dumps(r))

    def test_archive_no_plan_and_tick(self):
        with planner(SOURCE) as strategy:
            packet = json.loads(pack(fixture(strategy)))
        packet["mode"] = "archive"
        del packet["sha256"]
        packet["sha256"] = digest(packet)
        self.assertEqual(evaluate(json.dumps(packet).encode(),SOURCE)["status"],"blocked")
        s = example(0,SOURCE)
        s["control_inputs"]["market"]["quotes"]["AFKS"]["tick"] = .03
        s["control_hash"] = digest(s["control_inputs"])
        self.assertEqual(synthetic(json.dumps(s).encode(),self.root/"db",SOURCE)["status"],"blocked")

    def test_forward_exact(self):
        templates = [json.dumps(example(i,SOURCE)) for i in (0,1)]
        days = {}
        for i in range(31):
            d = date(2026,11,2)+timedelta(days=i)
            day = d.isoformat()
            days[day] = [day+"T11:00:00Z",day+"T13:00:00Z"] if d.weekday()<5 else None
        db = self.root/"db"
        for n,day in enumerate([k for k,v in days.items() if v][:21]):
            for template in templates:
                s = json.loads(template.replace("2026-12-20",day))
                s["calendar"]["days"] = days
                s["control_hash"] = digest(s["control_inputs"])
                s["indices"]["IMOEX"] += n
                s["private_note"] = "PRIVATE_SENTINEL"
                raw = json.dumps(s).encode()
                r = synthetic(raw,db,SOURCE)
                self.assertEqual(r["status"],"synthetic_only")
                self.assertEqual(r["missed"],0)
                self.assertIsNone(r["models"]["v2"]["net_pnl_rub"])
                self.assertFalse(any(x in json.dumps(r) for x in
                    ("PRIVATE_SENTINEL","AFKS","GAZP","SBER","positions",'"shares"',"verified","token")))
                if n in (5,20):
                    self.assertAlmostEqual(r["benchmarks"]["IMOEX"],n/100)
                    self.assertGreater(r["models"]["control"]["turnover"],0)
        self.assertTrue(synthetic(raw,db,SOURCE)["duplicate"])
