import json
import tempfile
import unittest
from pathlib import Path
from hashlib import sha256
from portfolio_engine.storage.research_evidence_import import load_payload

class ResearchImportTests(unittest.TestCase):
    def test_hash_bound_ledger_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            data=b"%PDF-test"
            digest=sha256(data).hexdigest()
            (root/f"TEST_{digest}.pdf").write_bytes(data)
            rows=[]
            for year in (2024,2025):
                rows.append(dict(instrument="TEST",reporting_year=year,reporting_basis="IFRS",
                    source_sha256=digest,source_url="https://example.com/report.pdf",
                    retrieved_at="2026-12-19T10:00:00+00:00",observed_available_at="2026-12-19T10:00:00+00:00",
                    review_status="scored",currency="RUB",unit="million",production_persistence_enabled=False,
                    evidence_id=sha256(f"TEST|{year}|IFRS|{digest}".encode()).hexdigest(),
                    metrics=dict(revenue=200,net_income=20,total_assets=100,equity=60,total_debt=30,operating_cash_flow=25),
                    eligible_for_existing_quality_ranking=True,extraction_method="automatic_pdf_text_with_reviewed_row_validation"))
            (root/"reviewed_financial_evidence.json").write_text(json.dumps(dict(schema_version=1,production_persistence_enabled=False,annual_records=2,records=rows)))
            self.assertEqual(len(load_payload(root,1,"a"*40)),2)
            (root/f"TEST_{digest}.pdf").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                load_payload(root,1,"a"*40)
