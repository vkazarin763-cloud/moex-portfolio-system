import tempfile
import unittest
from datetime import datetime,timezone
from hashlib import sha256
from types import SimpleNamespace
from portfolio_engine.fundamentals.financial_evidence_ledger import make_rows,export_ledger

class LedgerTests(unittest.TestCase):
    def setUp(self):
        content=b"original reviewed document"
        digest=sha256(content).hexdigest()
        at=datetime(2026,12,19,tzinfo=timezone.utc)
        self.snapshot=SimpleNamespace(ticker="TEST",content=content,digest=digest,
                                      source={"url":"https://example.com/report.pdf"},retrieved_at=at)
        metrics={"revenue":200,"net_income":20,"total_assets":100,"equity":60,
                 "total_debt":30,"operating_cash_flow":25}
        self.record={"ticker":"TEST","status":"scored","reporting_basis":"IFRS",
                     "source_sha256":digest,"url":self.snapshot.source["url"],
                     "retrieved_at":at.isoformat(),"currency":"RUB","unit":"million",
                     "extraction_method":"automatic_pdf_text_with_reviewed_row_validation",
                     "metrics":{2024:dict(metrics),2025:dict(metrics)},
                     "quality":{"status":"scored","score":"80"}}

    def test_two_periods_and_idempotent_ids(self):
        rows=make_rows(self.record,self.snapshot)
        self.assertEqual(len(rows),2)
        self.assertNotEqual(rows[0]["evidence_id"],rows[1]["evidence_id"])
        self.assertEqual(rows,make_rows(self.record,self.snapshot))
        self.assertTrue(rows[0]["eligible_for_existing_quality_ranking"])
        self.assertFalse(rows[0]["production_persistence_enabled"])

    def test_non_ifrs_is_separate_even_with_diagnostic_score(self):
        record={**self.record,"status":"reviewed_disclosed_non_ifrs",
                "reporting_basis":"disclosed_consolidated_non_ifrs",
                "extraction_method":"manual_visual_review_of_official_report"}
        self.assertFalse(make_rows(record,self.snapshot)[0]["eligible_for_existing_quality_ranking"])

    def test_missing_metric_hash_and_units_block_export(self):
        for record in ({**self.record,"source_sha256":"0"*64},
                       {**self.record,"unit":"unknown"},
                       {**self.record,"metrics":{2024:{},2025:{}}},
                       {**self.record,"status":"downloaded_unreviewed"}):
            with self.assertRaises(ValueError):
                make_rows(record,self.snapshot)

    def test_failed_records_not_exported(self):
        with tempfile.TemporaryDirectory() as root:
            data=export_ledger([self.record,{"ticker":"FAIL","status":"downloaded_parse_blocked"}],
                               {"TEST":self.snapshot},root)
            self.assertEqual(data["annual_records"],2)
            self.assertEqual(data["reviewed_issuers"],1)
            self.assertEqual(data["not_exported"][0]["ticker"],"FAIL")
