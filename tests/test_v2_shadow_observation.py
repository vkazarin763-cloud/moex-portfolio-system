import copy
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from portfolio_engine.fundamentals import v2_shadow_observation as s
from portfolio_engine.fundamentals import research_overview as v2


class ShadowObservation(unittest.TestCase):
    def setUp(self):
        self.now = v2.parse_clock("2026-12-26T13:15:00Z")
        self.report = v2.overview(now=self.now)

    def test_registered_pending(self):
        r = s.observe(self.report, self.now)
        self.assertEqual(r["status"], "observation_only")
        self.assertEqual(r["coverage"]["registered"], 10)
        self.assertEqual(r["coverage"]["pending"], 10)
        self.assertEqual(r["coverage"]["scored"], 0)
        self.assertEqual(r["coverage"]["matched_consensus"], 0)
        self.assertEqual(r["coverage"]["expectation_events"], 16)
        self.assertFalse(r["trading"])
        self.assertFalse(r["recommendation"])
        self.assertFalse(r["allocation_changes"])
        self.assertFalse(r["provenance"]["source_freshness_verified"])
        self.assertIsNone(r["provenance"]["source_retrieval_age_seconds"])
        self.assertNotIn("forecasts", r)
        self.assertEqual(r["market_observation"]["status"], "not_loaded")

    def test_stale(self):
        r = s.observe(self.report, self.now + timedelta(days=8))
        self.assertEqual(r["status"], "stale_context")
        self.assertIn("frozen_context_older_than_seven_days",r["reasons"])

    def test_future(self):
        with self.assertRaises(ValueError):
            s.observe(self.report, self.now - timedelta(days=1))

    def test_tampering(self):
        for mutate in [
            lambda r: r["scorecard"].update(change_weights=True),
            lambda r: r.update(trading=0),
            lambda r: r.update(orders=[]),
            lambda r: r["forecasts"][0].update(base="123"),
            lambda r: r["sources"]["public_ingest"].update(mode="live_public_documents_only"),
            lambda r: r["scorecard"].update(scored=10),
        ]:
            changed = copy.deepcopy(self.report)
            mutate(changed)
            with self.assertRaises(ValueError):
                s.observe(changed, self.now)

    def test_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            report = v2.overview(folder, now=self.now)
            head = report["scorecard"]["original_head"]
            r = s.observe(report, self.now, journal=folder, expected_head=head)
            self.assertEqual(r["provenance"]["input_mode"], "journal_replay")
            for supplied in (None, "bad"):
                with self.assertRaises(ValueError):
                    s.observe(report, self.now, journal=folder, expected_head=supplied)
            self.assertEqual(list(folder.iterdir()), [])

    def test_external_live_claim_rejected(self):
        changed = copy.deepcopy(self.report)
        changed["sources"]["public_ingest"]["retrieved"] = self.now.isoformat()
        with self.assertRaises(ValueError):
            s.observe(changed,self.now)

    def test_bounded_and_duplicate_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"bad.json"
            for bad in (b"", b"x"*(s.MAX_BYTES+1), b'{"a":1,"a":2}'):
                p.write_bytes(bad)
                with self.assertRaises(ValueError):
                    s.bounded_json(p)

    def test_cli_no_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root/"overview.json"
            subprocess.run([sys.executable, "-m", v2.__name__, str(report)],
                           check=True,stdout=subprocess.PIPE)
            original = report.read_bytes()
            cmd = [sys.executable, "-m", s.__name__, str(report)]
            run = subprocess.run(cmd, check=True, capture_output=True,text=True)
            result = json.loads(run.stdout)
            self.assertFalse(result["live_execution"])
            self.assertEqual(result["coverage"]["pending"],10)
            self.assertEqual(report.read_bytes(),original)
            self.assertEqual(list(root.iterdir()),[report])
            report.write_bytes(b'{"trading":true}')
            failure = subprocess.run(cmd, capture_output=True,text=True)
            self.assertEqual(failure.returncode,2)
            self.assertEqual(failure.stdout,"")
            self.assertEqual(report.read_bytes(),b'{"trading":true}')


if __name__ == "__main__":
    unittest.main()
