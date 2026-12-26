"""Synthetic only. Direct parity with the independently loaded pinned planner."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from .control import PIN, UNITS, Snapshot, digest, evaluate, plan_snapshot, planner

SOURCE = Path(os.environ["CONTROL_SOURCE"]) if os.getenv("CONTROL_SOURCE") else None
from .synthetic_control import AT, fixture, pack


class Control(unittest.TestCase):
    def setUp(self):
        self.strategy = self.enterContext(planner(SOURCE))
        self.payload = fixture(self.strategy)

    def direct(self):
        p = self.payload
        return self.strategy.plan(p["market"]["quotes"],p["verified"]["rows"],p["news"],datetime.fromisoformat(AT))

    def parity(self):
        raw = pack(self.payload)
        targets, neutral, decisions = self.direct()
        with patch("requests.Session.request",side_effect=AssertionError("network")):
            r = evaluate(raw,SOURCE)
        self.assertEqual(r["targets"],{t.instrument:dict(direction=t.direction.value,weight=str(t.weight))
                                       for t in targets})
        self.assertEqual(r["neutral"],sorted(neutral))
        self.assertEqual(r["decisions"],{k:decisions[k] for k in self.payload["market"]["quotes"]})
        self.assertEqual(pack(self.payload),raw)
        return r

    def test_long_short_exit(self):
        r = self.parity()
        self.assertEqual(r["targets"]["AFKS"]["direction"],"LONG")
        self.assertEqual(r["targets"]["GAZP"]["direction"],"SHORT")
        self.assertEqual(r["exit_candidates"],["SBER"])

    def test_hold_borrow_and_news(self):
        self.payload["news"]["watch"] = ["SBER"]
        del self.payload["verified"]["rows"]["GAZP"]["borrow_at"]
        r = self.parity()
        self.assertEqual(r["held_without_target"],["SBER"])
        self.assertNotIn("GAZP",r["targets"])
        self.payload["news"]["watch"].extend(["AFKS","GAZP"])
        self.assertEqual(self.parity()["status"],"blocked")

    def test_gates(self):
        old = "2026-10-01T12:00:00+00:00"
        self.payload["market"]["quotes"]["AFKS"]["at"] = old
        self.assertEqual(self.direct()[2]["AFKS"]["reason"],"market")
        self.assertEqual(evaluate(pack(self.payload),SOURCE)["reason"],"quote_quality")
        del self.payload["verified"]["rows"]["AFKS"]
        self.assertEqual(self.direct()[2]["AFKS"]["reason"],"missing_verified_report")
        self.assertEqual(evaluate(pack(self.payload),SOURCE)["reason"],"incomplete_universe")
        self.payload["verified"]["research_revision"] = 2
        self.assertEqual(evaluate(pack(self.payload),SOURCE)["reason"],"revision_or_missing_verified")

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"input.json"
            path.write_bytes(pack(self.payload))
            cmd = [sys.executable,"-B","-m","portfolio_lab.control",str(path)]
            if SOURCE:
                cmd.extend(["--source",str(SOURCE)])
            self.assertEqual(json.loads(subprocess.check_output(cmd)),self.parity())
            self.assertEqual(evaluate(path.read_bytes(),Path(d))["status"],"blocked")
            self.assertEqual(evaluate(path.read_bytes().replace(b"10000000",b"20000000"))["reason"],"snapshot_hash")
