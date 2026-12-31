import hashlib
import io
import json
import unittest
import zipfile
from datetime import datetime, timezone
from unittest.mock import Mock
from pathlib import Path

from jan4 import PATH, REPO
from upstream import ENGINE, PRODUCER, preflight


class Workflow(unittest.TestCase):
    def setUp(self):
        t = self.t = 1799053200  # synthetic, 4 January 2027
        def iso(offset):
            return datetime.fromtimestamp(t+offset,timezone.utc).isoformat()
        self.cal = dict(day="2027-01-04",board="TQBR",segment="continuous",
                        start=t-100,end=t+100,known_at=t-60,source_at=t-60)
        repo = dict(full_name=REPO)
        self.r = dict(repository=repo,head_repository=repo,path=PATH,head_branch="main",
            event="schedule",id=12,run_number=3,run_attempt=1,status="completed",conclusion="success",
            created_at=iso(-200),updated_at=iso(-20))
        self.a = dict(name="current-market-cycle",id=90,workflow_run=dict(id=12),
                      expired=False,created_at=iso(-40))
        hashes = dict.fromkeys(("market_packet","baseline","identity","versioned_checkpoint"),"a"*64)
        self.b = dict(run_id=12,runs=dict(total_count=1,workflow_runs=[self.r]),
            artifacts=dict(total_count=1,artifacts=[self.a]),producer_pin=PRODUCER,engine_pin=ENGINE,
            required_start=t-3600,source_pins=hashes,issuer_keys=["issuer"],news_keys=["TEST"])
        sources = {k:dict(status="complete") for k in
                   ("listing","macro","news","disclosures","primary_cashflow")}
        for k in ("listing","macro"):
            sources[k]["observed_at"]=iso(-110)
        sources["news"].update(start=iso(-4000),end=iso(-120),coverage={"TEST":{}})
        self.p = dict(status="complete_within_limited_source_scope",observed_at=iso(-60),
            sources=sources,source_sha256=hashes,research_only=True,trading_enabled=False,
            financial_baseline_updated=False,rows=[dict(issuer_key="issuer",tickers=["TEST"],
            financial_period_end="2026-09-30",financial_inputs_changed=False)])

    def capture(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z:
            z.writestr("current_market_cycle.json",json.dumps(self.p))
            z.writestr("current_market_cycle.md","")
        raw=buf.getvalue()
        self.a["digest"]="sha256:"+hashlib.sha256(raw).hexdigest()
        return self.b,raw

    def verify(self,status="SOURCE_BLOCKED",capture=None):
        result=preflight(self.t,self.cal,capture or self.capture)
        self.assertEqual(result["status"],status)
        self.assertFalse(any(v for k,v in result.items() if k!="status"))

    def test_research_only(self):
        self.verify("RESEARCH_ONLY")

    def test_no_capture(self):
        spy=Mock()
        for now,expected in [(self.t-86400,"CLOSED"),(self.t,"UNKNOWN")]:
            self.assertEqual(preflight(now,None,spy)["status"],expected)
        spy.assert_not_called()

    def test_partial_despite_success(self):
        self.p["sources"]["news"]["status"]="partial"
        self.verify()

    def test_newer_failure(self):
        self.b["runs"].update(total_count=2,workflow_runs=[
            dict(self.r,id=11,run_number=2),self.r])
        self.r["conclusion"]="failure"
        self.verify()

    def test_rerun(self):
        self.r["run_attempt"]=2
        self.verify()
        self.r["run_attempt"]=1
        self.b["artifacts"].update(total_count=2,artifacts=[self.a,self.a])
        self.verify()

    def test_digest(self):
        b,raw=self.capture()
        self.verify(capture=lambda:(b,raw+b"x"))

    def test_missing(self):
        del self.p["sources"]["macro"]
        self.verify()

    def test_expired(self):
        self.p["observed_at"]="2026-12-30T20:46:02+00:00"
        self.verify()

    def test_workflow(self):
        w=(Path(__file__).resolve().parents[1]/".github/workflows/portfolio-readiness.yml").read_text()
        self.assertIn("needs.source_gate.outputs.candidate == 'true'",w)
        self.assertNotIn("portfolio-research-scheduled.yml -b main -s success",w)
        self.assertLess(w.index("python3 -B jan4_preflight/upstream.py"),w.index("secrets."))
