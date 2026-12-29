import json
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

import gate

HERE = Path(__file__).resolve().parent
SECRET = "CANARY_PRIVATE"
EXTRA = {k: {"unexpected": [SECRET]} for k in
         ("account", "order", "quote", "metadata", "token", "provider_error", "unknown")}


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def fixture(now):
    start = iso(now-120)
    fills = [dict(id=str(i), ticker="T"+str(i), qty=1 if i<35 else -1,
                  at=start, quote=start, execution_allowed=False, indicative=True,
                  reason=SECRET, metadata=EXTRA) for i in range(41)]
    anchor = gate.digest(gate.canonical(fills))

    def snapshot(seq, parent):
        at = iso(now-90+seq*30)
        positions = {f["ticker"]: {"qty": f["qty"]} for f in fills[:42-seq]}
        rows = [dict(ticker=t, qty=1, direction="LONG" if p["qty"]>0 else "SHORT",
                     **EXTRA) for t,p in positions.items()]
        closed = []
        if seq == 2:
            fills.append(dict(id="close", action="close", ticker="T40", qty=1,
                              at=at, quote=at, execution_allowed=False, indicative=True))
            closed.append(dict(entry_id="40", exit_id="close", **EXTRA))
        flags = dict(research_only=True, trading_enabled=False, **EXTRA)
        files = {name: json.dumps(EXTRA) for name in gate.REQUIRED}
        files["state-sha.txt"] = "a"*40
        files["experimental-paper.json"] = json.dumps(dict(
            observed_at=at, book=dict(fills=fills, last=at, positions=positions), **flags))
        files["experimental-trade-journal.json"] = json.dumps(dict(
            open_positions=rows, closed_trades=closed, **flags))
        return dict(schema="private/1", pin=gate.PIN, run=seq, attempt=1, seq=seq,
                    parent=parent, files=files)
    prev = gate.canonical(snapshot(1, "0"*64))
    current = snapshot(2, gate.digest(prev))
    return dict(schema="head/1", status="committed", seq=2, baseline41=anchor,
                sha256=gate.digest(gate.canonical(current))), prev, current


class Privacy(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time())
        self.head,self.old,self.new = fixture(self.now)

    def run_cli(self, good=False, raw=None):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            (path/"old").write_bytes(self.old)
            (path/"new").write_bytes(gate.canonical(self.new) if raw is None else raw)
            result = subprocess.run(["bash","-c",
                'python3 -I -S -B "$1" --check 3<old 4<new',"probe",str(HERE/"gate.py")],
                cwd=root, input=gate.canonical(self.head), capture_output=True, timeout=10)
            self.assertFalse(bool(result.stderr))
            self.assertFalse(SECRET.encode() in result.stdout)
            self.assertEqual(result.returncode,0 if good else 2)
            expected = dict(schema="paper-aggregate/1",status="blocked")
            if good:
                expected.update(status="offline_checked", open_count=40, closed_count=1,
                                new_fills=1, trading_enabled=False)
            self.assertTrue(json.loads(result.stdout) == expected)

    def repin(self):
        self.head["sha256"] = gate.digest(gate.canonical(self.new))

    def test_cli_restart(self):
        self.run_cli(True)
        self.run_cli(True)

    def test_missing_or_public(self):
        for raw in (b"",b'{"schema":"paper-aggregate/1"}',b'{"a":1,"a":2}'):
            self.head["sha256"]=gate.digest(raw)
            self.run_cli(raw=raw)

    def test_stale_future(self):
        for offset in (-97*3600,3600):
            self.head,self.old,self.new=fixture(self.now+offset)
            self.run_cli()

    def test_tampered(self):
        self.new["files"]["experimental-quotes.json"]="{}"
        self.run_cli()

    def test_partial(self):
        self.head["status"]="prepared"
        self.run_cli()
        self.head["status"]="committed"
        del self.new["files"]["portfolio-quality.json"]
        self.repin()
        self.run_cli()

    def test_wrong_parent(self):
        self.old+=b" "
        self.run_cli()

    def test_missing_receipt(self):
        self.head={}
        self.run_cli()

    def test_source(self):
        self.new["pin"]="f"*40
        self.repin()
        self.run_cli()

    def test_rollback(self):
        self.head["seq"]=3
        self.run_cli()

    def test_history(self):
        name="experimental-paper.json"
        p=json.loads(self.new["files"][name])
        p["book"]["fills"].reverse()
        self.new["files"][name]=json.dumps(p)
        self.repin()
        self.run_cli()

    def test_journal(self):
        name="experimental-trade-journal.json"
        j=json.loads(self.new["files"][name])
        j["closed_trades"][0]["entry_id"]="wrong"
        self.new["files"][name]=json.dumps(j)
        self.repin()
        self.run_cli()

    def test_schema_tracks_private_dependencies(self):
        workflow=(HERE.parent/".github/workflows/portfolio-readiness.yml").read_text()
        names=workflow.split("name: linked-readiness\n",1)[1].split("path: |",1)[1].split("retention-days:",1)[0]
        self.assertEqual(set(names.split()),gate.REQUIRED)


if __name__ == "__main__":
    unittest.main()
