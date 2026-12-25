from copy import deepcopy
from datetime import date
from pathlib import Path
import tempfile
import json
import unittest

from portfolio_engine.fundamentals import held_thesis_audit as a


DAY = date(2026, 12, 25)
STAMP = "2026-12-25T10:00:00+00:00"
ENTRY = "2026-12-22T10:00:00+00:00"


def safe(**kw):
    return dict(research_only=True, trading_enabled=False, **kw)


def fixture(reason="низкий P/E и положительный FCF", route="consumer"):
    f=dict(id="open", ticker="ABC", qty=2, at=ENTRY, reason=reason,
           risk="Период отчетности неизвестен", execution_allowed=False, indicative=True)
    p=dict(qty=2, issuer="INN:1", mark="10", reason=f["reason"], risk=f["risk"],
           execution_allowed=False, mark_fresh=False)
    paper=safe(observed_at=STAMP,book=dict(positions={"ABC":p},fills=[f]),
               paper_selection=dict(reviewed_tickers=["ABC"]))
    s=dict(status="assessed",assessment={"basis":"ifrs_basis_assertion_observed"},source_ref=None,blocker=None)
    row=dict(issuer="INN:1",tickers=["ABC"],position_count=1,gross_mark_rub="20",
             approved=False,eligible=False,valuation_packet_ready=False,effective_period="2026-09-30",
             effective_period_current=True,primary_numeric=True,evidence_tier="historical_primary_numeric",
             route_candidate=route, scope_next_action=None, current_reporting_scope=s,
             forward_drivers_required=["cash_capex"], evidence=[
                 dict(kind="primary_historical",module="cash",period="2026-09-30",
                      fields=dict(cfo=["3","4"],cfo_less_purchases=["-1","2"]),unit="RUB million",
                      artifact_sha256="hash",source_refs=[])])
    ledger=safe(paper_observed_at=STAMP,as_of=DAY.isoformat(),rows=[row],summary={"positions":1,"gross_mark_rub":"20"})
    coverage=safe(paper_observed_at=STAMP,as_of=DAY.isoformat())
    basis=safe(paper_observed_at=STAMP,as_of=DAY.isoformat(),rows=[dict(issuer="INN:1",tickers=["ABC"],period="2026-09-30",status="assessed",assessment=s["assessment"])])
    news=safe(rows=[dict(ticker="ABC",status="bounded_history_complete",events=[
        dict(published_at=ENTRY,deleted=False),dict(published_at="2026-12-26T00:00:00+00:00",deleted=False)])])
    return paper,coverage,ledger,basis,news


class TestHeldThesisAudit(unittest.TestCase):
    def test_exact_paper_match_and_counterpoint(self):
        r=a.build(*fixture(),DAY)
        self.assertEqual(r["summary"]["original_fill_matched"],1)
        self.assertEqual(r["summary"]["original_thesis_independently_verified"],0)
        x=r["rows"][0]
        self.assertEqual(x["historical_cash_claim_review"]["status"],"counterpoint_needs_review")
        self.assertIn("valuation_claim_not_independently_verified",x["quality_flags"])
        self.assertEqual(x["news_window"]["matched_event_count_before_snapshot"],1)
        self.assertFalse(x["execution_allowed"])
        self.assertEqual(x["thesis_status"],"requires_independent_review")

    def test_bank_do_not_apply_industrial_fcf(self):
        r=a.build(*fixture(route="bank_or_bank_group"),DAY)["rows"][0]
        self.assertEqual(r["historical_cash_claim_review"]["status"],"sector_metric_mismatch")
        self.assertNotIn("counterpoint_needs_review",r["quality_flags"])

    def test_unspecified_cash_sector_review(self):
        r=a.build(*fixture("положительный денежный поток",route="financial_or_holding"),DAY)["rows"][0]
        self.assertEqual(r["historical_cash_claim_review"]["status"],"sector_cash_definition_needs_review")

    def test_reopened_positionUsesLatestOpening(self):
        f=fixture()
        book=f[0]["book"]
        orig=book["fills"][0]
        close={**orig,"id":"close","qty":-2,"at":"2026-12-23T10:00:00+00:00"}
        reopen={**orig,"id":"reopen","at":"2026-12-24T10:00:00+00:00"}
        book["fills"] += [close,reopen]
        self.assertEqual(a.build(*f,DAY)["rows"][0]["original_fill_id"],"reopen")

    def test_entry_mismatch(self):
        f=fixture()
        f[0]["book"]["positions"]["ABC"]["reason"]="different"
        with self.assertRaisesRegex(ValueError,"entry text mismatch"):
            a.build(*f,DAY)

    def test_position_population_and_gross(self):
        f=fixture()
        f[2]["rows"][0]["gross_mark_rub"]="21"
        with self.assertRaisesRegex(ValueError,"gross mark identity"):
            a.build(*f,DAY)

    def test_scope_identity(self):
        f=fixture()
        f[3]["rows"][0]["period"]="2026-06-30"
        with self.assertRaisesRegex(ValueError,"basis row identity"):
            a.build(*f,DAY)

    def test_no_paper_permission(self):
        f=fixture()
        f[0]["trading_enabled"]=True
        with self.assertRaisesRegex(ValueError,"research artifact"):
            a.build(*f,DAY)

    def test_stale_evidence_or_no_data(self):
        f=fixture()
        f[2]["rows"][0].update(primary_numeric=False,effective_period_current=False,evidence=[])
        r=a.build(*f,DAY)["rows"][0]
        self.assertIn("stale_or_missing_current_report_period",r["quality_flags"])
        self.assertIn("current_numeric_evidence_missing",r["quality_flags"])
        self.assertEqual(r["historical_cash_claim_review"]["status"],"no_comparable_cash_metric")

    def test_metric_scope_and_cyrillic_pe(self):
        self.assertTrue(a.claims("Высокая Р/Е относительно аналогов")["valuation"])
        self.assertEqual(a.claims("отрицательный FCF")["cash_sign"],"negative")
        self.assertEqual(a.claims("рост денежного потока")["cash_sign"],"ambiguous")

    def test_exact_dated_subclaim(self):
        claim="Рост выручки (155.3 vs 148.2 млрд) и операционного денежного потока (18.5 vs 12.65 млрд) за 1П2026."
        item=dict(window="latest_period",period_end="2026-06-30",module="priority",unit="RUB million",
                  source_refs=[],metrics={"revenue":["155335","148216"],"cfo":["18531","12650"]})
        self.assertEqual(a.exact_growth_check("FIXR",claim,[item])["status"],"dated_numeric_subclaim_matches")
        item["metrics"]["cfo"][1]="12000"
        self.assertEqual(a.exact_growth_check("FIXR",claim,[item])["status"],"dated_numeric_subclaim_differs")

    def test_ttm_not_labelled_as_interim(self):
        r=fixture()[2]["rows"][0]
        e=r["evidence"][0];e["module"]="primary";e["fields"]={"after_purchases":-2};e["historical_ttm"]=e["fields"]
        self.assertEqual([x["window"] for x in a.observations(r)],["historical_ttm"])

    def test_hash_chain_checked(self):
        paper,cov,ledger,basis,news=fixture()
        def write(p,obj):
            p.write_text(json.dumps(obj))
            return a.digest(p.read_bytes())
        with tempfile.TemporaryDirectory() as d:
            paths=[Path(d)/str(i) for i in range(5)]
            ph=write(paths[0],paper)
            cov.update(paper_sha256=ph,state_sha256="state")
            ch=write(paths[1],cov)
            basis.update(state_sha256="state",coverage_sha256=ch,ledger_sha256="source")
            bh=write(paths[3],basis)
            ledger.update(state_sha256="state",coverage_sha256=ch,scope_audit_source_sha256="source",reporting_basis_artifact_sha256=bh)
            write(paths[2],ledger);write(paths[4],news)
            self.assertEqual(a.run(*paths,DAY)["summary"]["positions"],1)
            write(paths[0],{**paper,"extra":"tamper"})
            with self.assertRaisesRegex(ValueError,"artifact hash mismatch"):
                a.run(*paths,DAY)

class TestCurrentCorporateCashProxy(unittest.TestCase):
    def test_creation_cash_proxy_and_debt_kept_separate(self):
        f=fixture()
        e=f[2]['rows'][0]['evidence'][0]
        e.update(module='remaining',fields={'cfo':['3','4'],'creation_intangibles':['-2','-1'],
                 'cfo_less_reported_purchases':['-1','2'],'cfo_less_purchases_and_separate_payments':['-2','1']})
        row=a.build(*f,DAY)['rows'][0]
        self.assertEqual(row['historical_cash_claim_review']['status'],'counterpoint_needs_review')
        self.assertEqual(row['historical_observations'][0]['metrics']['creation_intangibles'],['-2','-1'])
        self.assertEqual(row['historical_observations'][0]['metrics']['cash_after_reported_purchases_proxy'],['-1','2'])
