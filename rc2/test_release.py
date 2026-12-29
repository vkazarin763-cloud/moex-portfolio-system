"""Run with -I -B and RC2_SOURCES pointing to the local input cache."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import run


class Release(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root=self.tmp/"private"
        self.inputs=Path(os.environ["RC2_SOURCES"]).resolve()

    def cli(self,success,sources=None):
        result=subprocess.run([sys.executable,"-I","-B",HERE/"run.py",
            "--sources",sources or self.inputs,"--private",self.root],capture_output=True)
        self.assertEqual(result.returncode,0 if success else 2)
        self.assertFalse(result.stderr)
        data=json.loads(result.stdout)
        self.assertFalse(data["trade_enabled"])
        self.assertEqual(data["status"],"offline_checked" if success else "blocked")
        return data

    def test_duplicate_corruption(self):
        report=self.cli(True)
        self.assertEqual(set(report["components"]),set(run.MODES))
        self.assertFalse(report["shared_ledger"] or report["comparable"] or report["live_eligible"])
        self.assertNotIn("nav",report)
        final=self.root/"committed"
        db=final/"signed/signed-v6.sqlite"
        before=db.stat().st_mtime_ns
        self.assertEqual(self.cli(True),report)
        self.assertEqual(db.stat().st_mtime_ns,before)
        db.write_bytes(b"damaged")
        self.cli(False)

    def test_wrong_pin(self):
        with patch.object(run,"MANIFEST","0"*64):
            with self.assertRaises(ValueError):
                run.dispatch(self.inputs,self.root)
        self.assertFalse((self.root/"committed").exists())

    def test_missing_or_untrusted(self):
        cache=self.tmp/"cache"
        cache.mkdir()
        run.stage(self.inputs,cache)
        p=cache/"quota/portfolio_lab/finam_source.py"
        p.write_bytes(b'raise RuntimeError("not approved")')
        self.cli(False,cache)
        p.unlink()
        self.cli(False,cache)
        p.symlink_to(self.inputs/"quota/portfolio_lab/finam_source.py")
        self.cli(False,cache)
        self.assertFalse((self.root/"committed").exists())

    def test_interrupt_retry(self):
        execute=run.execute
        def fail(mode,src,out):
            if mode=="signed":
                raise RuntimeError("crash")
            execute(mode,src,out)
        with patch.object(run,"execute",fail):
            with self.assertRaises(RuntimeError):
                run.dispatch(self.inputs,self.root)
        self.assertFalse((self.root/"committed").exists())
        self.cli(True)

    def test_writer_lock(self):
        self.root.mkdir(mode=0o700)
        fd=os.open(self.root,os.O_DIRECTORY|os.O_RDONLY)
        self.addCleanup(os.close,fd)
        fcntl.flock(fd,fcntl.LOCK_EX)
        self.cli(False)

    def test_offline_policy(self):
        import worker
        for event in ("socket.connect","socket.getaddrinfo","subprocess.Popen","os.system"):
            with self.assertRaises(RuntimeError):
                worker.offline(event,())


if __name__=="__main__":
    os.umask(0o077)
    unittest.main(verbosity=2)
