import json
from pathlib import Path
import subprocess
import sys
import tempfile
from datetime import timedelta
from unittest import TestCase
import preview as p


class Manual(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner, cls.demo=p.load()

    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))/"journal"
        self.cmd=[sys.executable,"-I","-B",p.__file__]
        self.assertIn("INITIALIZED",self.call("init"))

    def args(self,*args):
        return self.cmd+["--test",str(self.root),*args]

    def call(self,*args):
        return subprocess.check_output(self.args(*args),text=True)

    def test_isolated_import(self):
        subprocess.run([sys.executable,"-I","-B","-c",
            "import runpy; p=runpy.run_path('manual_draft/preview.py'); p['load']()"],check=True)

    def test_offline(self):
        import socket
        with self.assertRaises(PermissionError):
            socket.socket()

    def test_default(self):
        result=subprocess.run(self.cmd,capture_output=True,text=True)
        self.assertEqual(result.returncode,2)
        self.assertEqual(json.loads(result.stdout),dict(status="BLOCKED",submitted=False))

    def test_race_and_restart(self):
        children=[subprocess.Popen(self.args("start","1","1130"),stdout=subprocess.PIPE,
                                   text=True) for _ in range(2)]
        output=[c.communicate(timeout=15)[0] for c in children]
        self.assertEqual(sum("НЕ ОТПРАВЛЕНА" in s for s in output),1)
        self.assertEqual(sum("DUPLICATE" in s for s in output),1)
        self.assertIn("DUPLICATE",self.call("start","1","1630"))
        self.assertIn("STALE",self.call("start","2","1630"))

    def test_pause(self):
        self.assertIn("BUY",self.call("start","1","1130"))
        self.assertIn("PAUSED",self.call("pause"))
        self.assertIn("PAUSED",self.call("plus","2","1630"))
        with p.journal(self.root) as db:
            self.assertEqual(db.execute("SELECT state FROM events ORDER BY seq DESC LIMIT 1").fetchone()[0],"REVOKED")

    def test_conflict(self):
        self.call("start","1","1130")
        self.assertIn("CONFLICT",self.call("exit","1","1130"))
        self.assertIn("CONFLICT",self.call("start","1","1130"))

    def test_new(self):
        self.assertIn("BUY",self.call("start","1","1130"))
        self.assertIn("BUY",self.call("plus","2","1630"))
        self.assertIn("STALE",self.call("start","1","1130"))
        with p.journal(self.root) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT state FROM events ORDER BY seq")],
                             ["ISSUED","SUPERSEDED","ISSUED"])

    def emit(self,book,seconds=0,strategy=p.STRATEGY):
        with p.journal(self.root) as db:
            return p.transition(db,self.planner,self.demo.fixture(book),
                                self.demo.NOW+timedelta(seconds=seconds),1,"1130",strategy)

    def test_expiry(self):
        self.emit(self.demo.sample())
        self.assertEqual(self.emit(self.demo.sample(),25),("EXPIRED",None))

    def test_stale(self):
        self.assertEqual(self.emit(self.demo.sample(),60),("BLOCKED",None))

    def test_foreign(self):
        self.assertEqual(self.emit(self.demo.sample(),strategy="other"),("BLOCKED",None))
        self.assertEqual(self.emit(dict(self.demo.sample(),account="other")),("BLOCKED",None))

    def test_sell(self):
        s=self.call("exit","1","1630")
        self.assertIn("SELL",s)
        self.assertIn("штук 4",s)

    def test_unsettled(self):
        a=self.demo.sample("exit")
        a["fills"][0]["settled"]=False
        a["sellable"]["TEST"]=0
        self.assertEqual(self.emit(a),("BLOCKED",None))

    def test_rollback(self):
        with self.assertRaises(RuntimeError):
            with p.journal(self.root) as db:
                p.transition(db,self.planner,self.demo.fixture(self.demo.sample()),self.demo.NOW,1,"1130")
                raise RuntimeError()
        self.assertIn("BUY",self.call("start","1","1130"))

    def test_private(self):
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            self.emit(self.demo.sample())
