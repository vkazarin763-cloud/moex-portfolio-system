from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
import diagnostic as d


class Runtime(TestCase):
    def test_slots(self):
        with patch.object(d,"unique",return_value=False),patch.object(d.p,"verified",side_effect=AssertionError):
            for hour,status in (("11:30","duplicate_or_untrusted"),("16:30","duplicate_or_untrusted"),
                                ("16:36","off_slot"),("21:30","OUTSIDE_WINDOW")):
                self.assertEqual(d.current(d.p.stamp("2027-01-04T"+hour+"+03:00"),1,{})["status"],status)
            for day,status in [(1,"CLOSED"),(7,"duplicate_or_untrusted"),(11,"UNKNOWN")]:
                self.assertEqual(d.current(d.p.stamp(f"2027-01-{day:02}T11:30+03:00"),1,{})["status"],status)

    def test_deadline(self):
        for hour in (11,16):
            now=d.p.stamp(f"2027-01-04T{hour}:30+03:00")
            with patch.object(d,"unique",return_value=True),patch.object(d.p,"verified",return_value=(now,{}, {},None,{})),patch.object(d.p,"oldest",return_value=now-321*d.MIN):
                self.assertEqual(d.current(now,1,{})["status"],"expires_before_slot_end")

    def test_workflow(self):
        src=Path(".github/workflows/portfolio-readiness.yml").read_text()
        gate,old=src.split("\n  linked:\n")
        self.assertNotIn("secrets.",gate.split("\n  evening:")[0])
        self.assertIn("route.py slot",gate)
        self.assertTrue(old.startswith("    needs: holiday_gate\n    if: false"))
        self.assertLess(gate.index("id: clock"),gate.index("checkout@"))
        self.assertIn("no-ai-diagnostic-no-ledger-v1",Path("portfolio_holiday/source.py").read_text())

    def test_metadata(self):
        with patch.object(d,"unique",return_value=True):
            for reason in ("partial","latest","expired run","digest"):
                with patch.object(d.p,"verified",side_effect=ValueError(reason)):
                    self.assertEqual(d.current(d.p.stamp("2027-01-04T11:30+03:00"),1,{})["status"],reason)

    def test_queue(self):
        watch={("A","T"):"missing_comparable_filing",("B","T"):"primary_analysis"}
        result=d.queue(watch,[dict(issuer_key="A",tickers=["T","TP"])],{"TP":{"linked_publications":3}})
        self.assertEqual(result,dict(identity_unmatched=1,matched_watch=1,recheck_filings=1,news_uncovered=1))

    def test_no_clearance(self):
        result=d.queue({("A","T"):"primary_analysis"},[dict(issuer_key="A",tickers=["T"])],
                       {"T":{"linked_publications":0}})
        self.assertEqual(result,dict(matched_watch=1,zero_publications_not_clearance=1))

    def test_skip_history(self):
        import sys
        sys.path.insert(0,str(Path("portfolio_holiday").resolve()))
        import source
        def api(path):
            if path.startswith("workflows/"):
                return {"workflow_runs":[dict(id=x,run_number=x) for x in (2,1)]}
            if "artifacts?" in path:
                items=[] if path.startswith("runs/2") else [dict(name="linked-readiness",expired=False)]
                return dict(total_count=len(items),artifacts=items)
            if "jobs?" in path:
                return dict(total_count=2,jobs=[dict(name="holiday_gate",conclusion="success",
                    steps=[dict(name="no-ai-diagnostic-no-ledger-v1",conclusion="success")]),
                    dict(name="linked",conclusion="skipped")])
            return dict(id=int(path[-1]),path=".github/workflows/"+source.READY,head_branch="main",
                        head_repository=dict(full_name=source.REPO),status="completed",conclusion="success",run_attempt=1)
        with patch.object(source,"api",side_effect=api):
            self.assertIsNone(source.resolve("current","2"))
            self.assertEqual(source.resolve("history"),1)
