import hashlib
import io
import json
import os
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from .__main__ import benchmark_clock, prepare
from .demo import fixture
from .observe import Blocked, NAME, REPO, REPO_ID, WORKFLOW, latest, observe, unpack
from .sessions import digest


def archive(raw, name="current_market_cycle.json"):
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        z.writestr(name, raw)
    return f.getvalue()


def info(blob):
    return dict(size_in_bytes=len(blob), digest="sha256:"+hashlib.sha256(blob).hexdigest())


class Observe(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 25, 10, tzinfo=timezone.utc)
        repo = dict(id=REPO_ID, full_name=REPO)
        sha = "847a0d2877a307ee36beaa2b5003dba325d245e8"
        self.run_meta = dict(repository=repo, head_repository=repo, id=51763241478,
                             head_branch="main", workflow_id=461212510,
                             path=".github/workflows/"+WORKFLOW, head_sha=sha,
                             status="completed", conclusion="success",
                             run_started_at="2026-12-25T09:30:02Z", updated_at="2026-12-25T09:31:07Z")
        source = dict(research_only=True, trading_enabled=False,
                      status="complete_within_limited_source_scope",
                      source_sha256=dict.fromkeys(("identity","baseline","market_packet",
                                                   "versioned_checkpoint"), "a"*64),
                      observed_at="2026-12-25T09:31:02Z",
                      sources=dict(news=dict(end="2026-12-25T09:30:34Z",
                                             status="complete",coverage={"AAA":{}})),
                      rows=[dict(tickers=["AAA"], financial_period_end="2026-09-30",
                                 news_reporting_watch=[],index_document_watch=[],
                                 financial_fields_to_verify=[])])
        self.blob = archive(json.dumps(source))
        self.item = dict(id=17840450102, name=NAME, expired=False,
                         created_at="2026-12-25T09:31:03Z", expires_at="2027-01-24T09:31:02Z",
                         workflow_run=dict(id=51763241478, head_sha=sha, head_branch="main",
                                           repository_id=REPO_ID, head_repository_id=REPO_ID),
                         **info(self.blob))
        self.paths = []

    def fetch(self, path, limit):
        self.paths.append(path)
        if path.startswith("workflows/"):
            return json.dumps(dict(workflow_runs=[self.run_meta]))
        if path.startswith("runs/"):
            return json.dumps(dict(total_count=1, artifacts=[self.item]))
        self.assertEqual(path, "artifacts/17840450102/zip")
        return self.blob

    def test_import_and_stale(self):
        meta = {}
        self.assertEqual(latest(self.fetch,self.now,["AAA"],meta)["status"], "limited")
        self.assertEqual(meta["artifact_id"], 17840450102)
        self.assertEqual(len(self.paths), 3)
        with self.assertRaisesRegex(Blocked,"stale_artifact"):
            latest(self.fetch,self.now+timedelta(hours=6),["AAA"],{})
        self.assertEqual(len(self.paths), 5)

    def test_trust_boundary(self):
        self.run_meta["head_branch"] = "fork"
        with self.assertRaisesRegex(Blocked, "wrong_run"):
            latest(self.fetch,self.now,["AAA"],{})
        self.run_meta["head_branch"] = "main"
        self.item["workflow_run"]["head_sha"] = "f"*40
        with self.assertRaisesRegex(Blocked, "wrong_artifact"):
            latest(self.fetch,self.now,["AAA"],{})
        with self.assertRaisesRegex(Blocked,"digest_mismatch"):
            unpack(self.blob,dict(self.item,digest="sha256:"+"0"*64))
        bad = archive("{}", "../current_market_cycle.json")
        with self.assertRaisesRegex(Blocked,"zip_path"):
            unpack(bad,info(bad))
        with self.assertRaisesRegex(Blocked,"archive_size"):
            unpack(self.blob,dict(self.item,size_in_bytes=4000001))

    def test_no_auth(self):
        with patch.dict(os.environ,{},clear=True), patch("portfolio_lab.observe.read") as read:
            r = observe(["AAA"])
            read.assert_not_called()
            self.assertEqual(r["source_status"],"auth_unavailable")
            self.assertEqual(r["fills"],0)

    def test_clock(self):
        assets = {"AAA":{"quote":{"at":(self.now-timedelta(seconds=1)).isoformat()}}}
        def clock(seconds):
            return benchmark_clock(assets,(self.now-timedelta(seconds=seconds)).isoformat(),self.now)
        self.assertEqual(clock(1.2),dict(age_s=1.2,lag_s=.2))
        self.assertIsNone(clock(.9))
        self.assertIsNone(clock(31.01))
        self.assertIsNone(clock(-1))

    def test_zero_buy_requires_bound_tariff(self):
        s = fixture(0)
        t = s["tariff"]
        now = datetime.fromisoformat(s["as_of"])
        t["buy_bps"] = 0
        self.assertEqual(prepare(s,s["assets"],now,{})[0],"commission")
        t["hash"] = digest({k:v for k,v in t.items() if k != "verified"})
        self.assertIsNone(prepare(s,s["assets"],now,{})[0])
        t["verified"] = False
        self.assertEqual(prepare(s,s["assets"],now,{})[0],"unverified_tariff")
