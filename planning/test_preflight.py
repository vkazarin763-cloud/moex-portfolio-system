import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import check as p
from test_state import cycles
from unittest.mock import patch
import unittest
import tempfile
import os
import subprocess
import json

NOW=int(p.datetime.fromisoformat("2026-12-30T07:30:00+03:00").timestamp())


class Planning(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("time.time",return_value=NOW))
        store=self.root/"store"
        self.quota=self.root/"quota"
        p.state.initialize(store)
        event=cycles(NOW)[0]
        p.state.commit(store,*event,NOW)
        self.trust=event[0]
        p.budget.initialize(self.quota)
        self.policy=p.gate.canonical(dict(provider="groq",start=NOW,known=NOW,stop=NOW+3600,
             calls=100,tokens=200000,metadata="a"*64,routes={"mock:analysis":
             dict(calls=100,tokens=200000,billing="free_only")}))
        self.pin=p.gate.digest(self.policy)
        config=self.root/"policy.json"
        config.write_bytes(self.policy)
        config.chmod(0o600)

    def probe(self,now=NOW):
        return p.probe(self.root,self.trust,self.pin,"mock:analysis",now)

    def reserve(self,i,tokens):
        p.budget.reserve(self.quota,self.policy,self.pin,"groq","mock","analysis",f"{i:064x}",1,tokens-1)

    def test_lock(self):
        fd=os.open(self.root,os.O_DIRECTORY)
        try:
            p.fcntl.flock(fd,p.fcntl.LOCK_EX)
            self.assertEqual(self.probe(),"overlap")
        finally:
            os.close(fd)
        self.assertEqual(self.probe(),"trusted_inputs_unavailable")
        self.assertEqual(self.probe(),"duplicate")
        with p.state.database(self.quota,"ro") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM attempts").fetchone(),(0,))

    def test_crash_after_marker(self):
        with patch.object(os,"fsync",side_effect=OSError):
            self.assertRaises(OSError,self.probe)
        self.assertEqual(self.probe(),"duplicate")

    def test_missing(self):
        (self.root/"store").rename(self.root/"away")
        self.assertRaises(OSError,self.probe)
        (self.root/"away").rename(self.root/"store")
        self.assertEqual(self.probe(),"trusted_inputs_unavailable")

    def test_time(self):
        self.assertEqual(self.probe(NOW+60),"outside_slot")
        for h in (4,9,14):
            self.assertEqual(self.probe(NOW+3600*h),"stale_checkpoint")

    def test_budget(self):
        self.reserve(1,112501)
        self.assertEqual(self.probe(),"budget_unavailable")

    def test_attempts(self):
        for i in range(46):
            self.reserve(i,2)
        self.assertEqual(self.probe(),"budget_unavailable")

    def test_boundary(self):
        for i in range(45):
            self.reserve(i,2500)
        self.assertEqual(self.probe(),"trusted_inputs_unavailable")

    def test_wrong_pin(self):
        self.pin="b"*64
        self.assertEqual(self.probe(),"budget_unavailable")

    def test_wrong_head(self):
        self.trust=cycles(NOW)[1][0]
        self.assertRaises(ValueError,self.probe)

    def test_branch(self):
        with patch.dict(os.environ,{},clear=True), patch.object(sys,"argv",["check","--manual"]), \
                patch.object(subprocess,"check_output",return_value=b"refs/heads/main"):
            self.assertEqual(p.manual(),"branch_denied")

    def test_private_output(self):
        from io import BytesIO,StringIO
        from contextlib import redirect_stdout
        req=p.gate.canonical(dict(root=str(self.root),state=json.loads(self.trust),
                                  policy_pin=self.pin,route="mock:analysis"))
        out=StringIO()
        with patch.dict(os.environ,{},clear=True), patch.object(sys,"argv",["check","--manual"]), \
                patch.object(subprocess,"check_output",return_value=p.BRANCH.encode()), \
                patch.object(os,"fdopen",return_value=BytesIO(req)), redirect_stdout(out):
            self.assertEqual(p.main(),2)
        self.assertEqual(json.loads(out.getvalue()),dict(status="BLOCKED",reason="trusted_inputs_unavailable",
                                                          analysis=False,draft=False,calls=0))

    def test_entry(self):
        cmd=[sys.executable,"-I","-S","-B",p.__file__]
        for extra,env in [(["--manual"],dict(GITHUB_ACTIONS="true")), (["CANARY_PRIVATE"],{})]:
            r=subprocess.run(cmd+extra,env=env,capture_output=True)
            self.assertEqual(r.returncode,2)
            self.assertFalse(r.stderr)
            self.assertEqual(json.loads(r.stdout),dict(status="BLOCKED",reason="trigger_denied",
                                                     analysis=False,draft=False,calls=0))


if __name__=="__main__":
    unittest.main()
