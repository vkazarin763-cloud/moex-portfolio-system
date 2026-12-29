import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from . import __main__ as u


class Integrated(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def cli(self,step,ok=True):
        r=subprocess.run([sys.executable,"-B","-m","unified","--private",self.root,
                          "--demo-step",str(step)],capture_output=True,timeout=15)
        self.assertFalse(r.stderr or b"PRIVATE_CANARY" in r.stdout)
        self.assertEqual(r.returncode,0 if ok else 2)
        out=json.loads(r.stdout)
        expected=dict(schema="paper-aggregate/1",status="blocked")
        if ok:
            expected.update(status="offline_checked",closed_count=0,open_count=41,
                            new_fills=0,trading_enabled=False)
        self.assertEqual(out,expected)

    def head(self):
        with u.state.database(self.root/"demo-state","ro") as db:
            raw,aux=db.execute("SELECT raw,aux FROM revisions ORDER BY seq DESC LIMIT 1").fetchone()
        return u.decode(raw),u.decode(aux)["monitor"]

    def calls(self):
        with u.state.database(self.root/"demo-quota","ro") as db:
            return db.execute("SELECT count(*) FROM attempts").fetchone()[0]

    def test_cli_watch_and_replay(self):
        self.cli(1)
        raw,m=self.head()
        self.assertEqual(m["diagnostics"]["before_news"],"PAPER_ELIGIBLE")
        self.assertEqual(m["projection"]["news_status"],"event_watch")
        paper=json.loads(raw["files"][u.PAPER])
        self.assertEqual(paper["book"]["fills"],u.fx.seed()["fills"])
        self.assertEqual(paper["decisions"][0]["entry_status"],"WATCH")
        self.cli(1)
        self.assertEqual(self.calls(),2)
        self.assertEqual(self.head(),(raw,m))
        self.cli(3,False)

    def test_missing_provenance_conflict_and_stale(self):
        self.cli(1)
        _,prior=self.head()
        self.cli(2)
        _,m=self.head()
        self.assertEqual(m["diagnostics"]["financial_receipts"],0)
        self.assertEqual(m["diagnostics"]["before_news"],"WATCH")
        self.assertEqual(m["report"]["status"],"version_conflict")
        self.assertEqual(m["report"]["until"],prior["report"]["until"])
        self.assertEqual(len(m["projection"]["pending_refs"]),14)
        self.assertEqual(m["report"]["omitted"],4)
        self.assertEqual(m["report"]["latest"][0]["reason"],"license")
        self.assertEqual(m["comparison"]["reason"],"stale")
        self.assertEqual(m["comparison"]["baseline"],prior["comparison"]["baseline"])

    def test_quota_exhaustion(self):
        for step in (1,2,3,3):
            self.cli(step)
        _,m=self.head()
        self.assertEqual(self.calls(),4)
        self.assertEqual(m["diagnostics"]["budget"],"blocked")
        self.assertEqual(m["report"]["calls"],0)
        self.assertEqual(m["report"]["pending"],14)
        self.assertTrue(m["comparison"]["synchronous"])
        self.cli(2,False)

    def test_interruption(self):
        self.cli(1)
        prior=self.head()
        def crash(stage):
            if stage==target:
                raise RuntimeError("PRIVATE_CANARY")
        for target in ("before","after"):
            with self.assertRaises(RuntimeError):
                u.run(self.root,2,crash)
            self.assertEqual(self.calls(),4)
            if target=="before":
                self.assertEqual(self.head(),prior)
            else:
                self.assertEqual(self.head()[0]["seq"],3)
        self.cli(2)
        self.assertEqual(self.calls(),4)

    def test_unknown_attempt_cannot_retry(self):
        with patch.object(u.fx,"page",side_effect=RuntimeError("timeout")):
            with self.assertRaises(RuntimeError):
                u.run(self.root,1)
        self.cli(1,False)
        self.assertEqual(self.calls(),1)
        self.assertEqual(self.head()[0]["seq"],1)

    def test_tampered_monitor_capture(self):
        self.cli(1)
        prior=self.head()
        with patch.object(u.fx,"page",return_value={"status":429}):
            with self.assertRaises(ValueError):
                u.run(self.root,2)
        self.assertEqual(prior,self.head())

    def test_single_writer(self):
        with self.root_fd() as fd:
            u.fcntl.flock(fd,u.fcntl.LOCK_EX)
            self.cli(1,False)
        self.cli(1)

    def root_fd(self):
        from contextlib import contextmanager
        @contextmanager
        def locked():
            fd=u.os.open(self.root,u.os.O_RDONLY|u.os.O_DIRECTORY)
            try:
                yield fd
            finally:
                u.os.close(fd)
        return locked()
