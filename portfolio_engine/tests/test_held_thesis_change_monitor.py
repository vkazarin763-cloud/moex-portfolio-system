from copy import deepcopy
from datetime import datetime
import unittest

from portfolio_engine.fundamentals import held_thesis_change_monitor as m


DAY="2026-12-25"
PAPER="2026-12-25T10:00:00+00:00"
FIRST="2026-12-25T10:10:00+00:00"
NEXT="2026-12-25T10:20:00+00:00"
LAST="2026-12-25T10:30:00+00:00"


def safe(**kw):
    return dict(research_only=True,trading_enabled=False,**kw)


def ref(h="a",period="2026-09-30"):
    return dict(period=period,url="https://example.test/filing",pdf_sha256=h*64,raw_sha256=h*64)


def event(version=1,deleted=False):
    return dict(source="finam",id=1,version=version,published_at=PAPER,title="A disclosure lead",
                deleted=deleted,content_sha256="b"*64)


def snapshot():
    metric=dict(module="cash",window="latest_period",metric="cash_after_reported_purchases_proxy",
                period="2026-09-30",unit="RUB million",values=["100","90"],
                proxy_construction="cfo_less_purchases",source_refs=[ref()],artifact_sha256="c"*64)
    scope=dict(status="assessed",basis="ifrs_basis_assertion_observed",review="review_not_established",
               assurance_complete=False,source=ref(),scope_next_action="verify_review_availability")
    row=dict(ticker="ABC",issuer="INN:1",direction="LONG",original_fill_id="open1",
             original_entry_at="2026-12-22T09:00:00+00:00",original_thesis_sha256="d"*64,
             period="2026-09-30",scope=scope,primary_numeric=True,evidence_tier="historical_primary_numeric",
             metrics={"cash|latest_period|cash_after_reported_purchases_proxy":metric},
             flags=[],route="consumer",news_status="bounded_history_complete",news_current={"finam:1":event()})
    return dict(as_of=DAY,paper_observed_at=PAPER,input_sha256={"ledger":"e"*64,"thesis":"f"*64,"news":"1"*64},rows={"ABC":row})


class TestThesisChangeMonitor(unittest.TestCase):
    def baseline(self):
        return m.build(snapshot(),FIRST)

    def test_baseline_and_duplicate(self):
        p=self.baseline()
        self.assertEqual(p["status"],"baseline")
        self.assertEqual(p["summary"]["baseline_positions"],1)
        self.assertEqual(p["summary"]["newly_observed_headline_leads"],0)
        q=m.build(snapshot(),NEXT,p)
        self.assertEqual(q["status"],"duplicate_snapshot")
        self.assertEqual(q["summary"]["changed_evidence_positions"],0)

    def test_out_of_order_or_timestamp_conflict(self):
        x=snapshot()
        p=self.baseline()
        with self.assertRaisesRegex(ValueError,"out-of-order"):
            m.build(x,"2026-12-25T10:05:00+00:00",p)
        x["rows"]["ABC"]["flags"]=["new"]
        with self.assertRaisesRegex(ValueError,"conflicting snapshot timestamp"):
            m.build(x,FIRST,p)

    def test_integrity(self):
        p=self.baseline()
        p["snapshot"]["rows"]["ABC"]["flags"]=["tampered"]
        with self.assertRaisesRegex(ValueError,"previous snapshot integrity"):
            m.build(snapshot(),NEXT,p)

    def test_changed_pdf_revision_same_period(self):
        p=self.baseline();x=snapshot()
        row=x["rows"]["ABC"];row["scope"]["source"]=ref("b")
        metric=next(iter(row["metrics"].values()))
        metric.update(values=["120","90"],source_refs=[ref("b")])
        result=m.build(x,NEXT,p)
        statuses=[c["status"] for c in result["changes"][0]["financial_changes"]]
        self.assertIn("source_revision_changed",statuses)
        change=next(c for c in result["changes"][0]["financial_changes"] if c["status"]=="source_revision_changed")
        self.assertEqual(change["previous"]["values"][0],"100")
        self.assertEqual(change["current"]["values"][0],"120")
        self.assertIsNone(change["delta"])
        self.assertFalse(result["changes"][0]["thesis_invalidated"])

    def test_older_period_and_unit_mismatch(self):
        p=self.baseline();x=snapshot()
        metric=next(iter(x["rows"]["ABC"]["metrics"].values()))
        metric["period"]="2026-06-30"
        r=m.build(x,NEXT,p)
        self.assertIn("source_period_regressed",r["summary"]["observed_evidence_changes"])
        metric["unit"]="RUB thousand"
        r=m.build(x,NEXT,p)
        self.assertIn("metric_definition_or_unit_changed",r["summary"]["observed_evidence_changes"])
        self.assertNotIn("source_period_regressed",r["summary"]["observed_evidence_changes"])

    def test_module_artifact_hash_change_not_issuer_change(self):
        p=self.baseline();x=snapshot()
        next(iter(x["rows"]["ABC"]["metrics"].values()))["artifact_sha256"]="f"*64
        r=m.build(x,NEXT,p)
        self.assertEqual(r["summary"]["changed_evidence_positions"],0)

    def test_recovered_numeric_evidence_baseline_not_economic_shift(self):
        p=snapshot();p["rows"]["ABC"]["primary_numeric"]=False
        p["rows"]["ABC"]["metrics"]={}
        r=m.build(snapshot(),NEXT,m.build(p,FIRST))
        self.assertIn("newly_available_evidence",r["summary"]["observed_evidence_changes"])
        self.assertEqual(r["summary"]["independently_confirmed_thesis_invalidations"],0)

    def test_new_lifecycle(self):
        p=self.baseline();x=snapshot()
        x["rows"]["ABC"]["original_fill_id"]="open2"
        r=m.build(x,NEXT,p)
        self.assertEqual(r["summary"]["baseline_positions"],1)
        self.assertEqual(r["changes"][0]["financial_changes"],[])

    def test_thesis_mutation_rejected(self):
        p=self.baseline();x=snapshot()
        x["rows"]["ABC"]["original_thesis_sha256"]="e"*64
        with self.assertRaisesRegex(ValueError,"original opening thesis changed"):
            m.build(x,NEXT,p)

    def test_absence_from_news_window_not_retraction(self):
        p=self.baseline();x=snapshot();x["rows"]["ABC"]["news_current"]={}
        q=m.build(x,NEXT,p)
        self.assertEqual(q["summary"]["explicitly_deleted_headline_leads"],0)
        self.assertIn("finam:1",q["news_history"]["ABC"])
        y=m.build(snapshot(),LAST,q)
        self.assertEqual(y["summary"]["newly_observed_headline_leads"],0)

    def test_headline_revision_explicit_delete_and_conflict(self):
        p=self.baseline();x=snapshot()
        x["rows"]["ABC"]["news_current"]["finam:1"]=event(2,True)
        q=m.build(x,NEXT,p)
        self.assertEqual(q["summary"]["explicitly_deleted_headline_leads"],1)
        y=m.build(snapshot(),LAST,q)
        self.assertEqual(y["changes"][0]["news_changes"]["integrity_issues"][0]["status"],"older_headline_revision_ignored")
        self.assertEqual(y["summary"]["verified_material_corporate_events"],0)

    def test_news_first_coverage_baseline(self):
        p=snapshot();p["rows"]["ABC"]["news_status"]="not_supplied";p["rows"]["ABC"]["news_current"]={}
        r=m.build(snapshot(),NEXT,m.build(p,FIRST))
        self.assertTrue(r["changes"][0]["news_baseline"])
        self.assertEqual(r["summary"]["newly_observed_headline_leads"],0)

    def test_new_headline_not_material_verified(self):
        p=self.baseline();x=snapshot()
        x["rows"]["ABC"]["news_current"]["finam:2"]={**event(),"id":2}
        r=m.build(x,NEXT,p)
        self.assertEqual(r["summary"]["newly_observed_headline_leads"],1)
        self.assertEqual(r["summary"]["verified_material_corporate_events"],0)

    def test_input_hash_rejection(self):
        l=safe(as_of=DAY,paper_observed_at=PAPER,rows=[],summary={"positions":0})
        t=safe(as_of=DAY,paper_observed_at=PAPER,rows=[],input_sha256={"reviewed_ledger":"a"*64,"news":None})
        with self.assertRaisesRegex(ValueError,"thesis/ledger hash"):
            m.current_snapshot(l,t,None,"b"*64,"c"*64,None)
        self.assertEqual(m.current_snapshot(l,t,None,"a"*64,"c"*64,None)["rows"],{})

    def test_duplicate_headline_source_identity_rejected(self):
        e=event()
        n=safe(rows=[dict(ticker="ABC",status="complete",events=[e,e])])
        with self.assertRaisesRegex(ValueError,"duplicate headline identity"):
            m.events_for(n,datetime.fromisoformat(PAPER))
