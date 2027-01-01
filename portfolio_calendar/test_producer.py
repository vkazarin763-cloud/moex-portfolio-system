from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
import tempfile
import os
import json
import zipfile
import io
import producer as p


class Source(TestCase):
    def setUp(self):
        self.t=p.stamp("2027-01-04T09:00:00Z")
        self.r=dict(id=1,run_number=1,path=p.PATH,repository=dict(full_name=p.REPO),
                    head_repository=dict(full_name=p.REPO),head_branch="main",head_sha="b"*40,
                    event="schedule",run_attempt=1,status="completed",conclusion="success",
                    created_at="2027-01-04T08:00:00Z",updated_at="2027-01-04T08:30:00Z")
        self.a=dict(id=2,name="current-market-cycle",expired=False,size_in_bytes=100,
                    workflow_run=dict(id=1,head_sha="b"*40,head_branch="main"),
                    created_at="2027-01-04T08:25:00Z",digest="sha256:"+"a"*64)

    def test_newer(self):
        for status in ["queued","in_progress","completed"]:
            runs=[dict(self.r,id=2,run_number=2,status=status,conclusion="failure"),self.r]
            with self.assertRaises(ValueError):
                p.select(dict(total_count=2,workflow_runs=runs),self.t)

    def test_run(self):
        for change in [dict(run_attempt=2),dict(head_branch="other"),dict(path="other"),
                       dict(created_at="2027-01-04T01:00:00Z"),dict(updated_at="2027-01-04T09:01:00Z")]:
            with self.assertRaises(ValueError):
                p.select(dict(total_count=1,workflow_runs=[dict(self.r,**change)]),self.t)

    def test_artifacts(self):
        for items in [[],[self.a,self.a],[dict(self.a,expired=True)],[dict(self.a,digest="")]]:
            with self.assertRaises(ValueError):
                p.artifact(self.r,dict(total_count=len(items),artifacts=items))

    def test_workflow(self):
        w=Path(".github/workflows/portfolio-readiness.yml").read_text()
        self.assertNotIn("portfolio-research-scheduled.yml -b main -s success",w)
        self.assertLess(w.index("handoff/portfolio_calendar/producer.py"),w.index("secrets."))
        self.assertNotIn("steps.latest",w)

    def test_materialize(self):
        raw=io.BytesIO()
        at="2027-01-04T08:24:00Z"
        sources={k:dict(status="complete",observed_at=at) for k in
                 ("listing","macro","disclosures","primary_cashflow","news")}
        sources["news"].update(start="2026-12-28T08:24:00Z",end=at,coverage={"TEST":dict(
            linked_publications=0,reporting_or_operations_candidates=0,tagged_disclosure_watches=0)})
        body=json.dumps(dict(status="complete_within_limited_source_scope",research_only=True,
            trading_enabled=False,financial_baseline_updated=False,source_sha256={"mock":"pin"},
            observed_at=at,sources=sources,rows=[dict(issuer_key="x",tickers=["TEST","TESTP"],
            financial_inputs_changed=False)]),indent=2).encode()
        with zipfile.ZipFile(raw,"w") as z:
            z.writestr("current_market_cycle.json",body)
            z.writestr("current_market_cycle.md","")
        self.a.update(digest="sha256:"+p.sha256(raw.getvalue()).hexdigest(),size_in_bytes=len(raw.getvalue()))
        with tempfile.TemporaryDirectory() as root, patch.object(p,"datetime",wraps=p.datetime) as dt, \
             patch.object(p,"reference",return_value=({"mock":"pin"},{"x":["TEST","TESTP"]})), \
             patch.object(p,"github",return_value=raw.getvalue()), patch.object(p,"newest") as newest:
            dt.now.return_value=self.t
            cwd=os.getcwd()
            try:
                os.chdir(root)
                newest.side_effect=[(self.r,self.a),(dict(self.r,id=3),self.a)]
                with self.assertRaises(ValueError):
                    p.handoff()
                self.assertFalse(Path("market").exists())
                newest.side_effect=None
                newest.return_value=(self.r,self.a)
                import dispatch as d
                dt.now.return_value=p.stamp("2027-01-04T08:30:00Z")
                with patch.object(d,"unique",return_value=True):
                    self.assertEqual(d.dispatch(dt.now.return_value,5)["status"],"limited_research")
                self.assertFalse(Path("market").exists())
                p.handoff()
                self.assertEqual(Path("market/current_market_cycle.json").read_bytes(),body)
            finally:
                os.chdir(cwd)
