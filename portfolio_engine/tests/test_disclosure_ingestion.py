import unittest
from datetime import date, datetime, timezone
from hashlib import sha256
from io import BytesIO
from unittest.mock import Mock
from openpyxl import Workbook

from portfolio_engine.fundamentals.disclosure_ingestion import ingest_disclosure_statements
from portfolio_engine.fundamentals.disclosure_ru import DisclosureDocument, DocumentSnapshot
from portfolio_engine.fundamentals.issuer_mapping import InstrumentIssuerMapping, IssuerIdentity


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


def annual_workbook():
    wb = Workbook()
    ws = wb.active
    ws.title = "Отчетность, млн руб."
    ws.append(["Показатель", "2025 год", "2024 год"])
    rows = [
        ("Выручка", 1200, 1000),
        ("Чистая прибыль", 120, 100),
        ("Итого активы", 9000, 8000),
        ("Итого капитал", 4000, 3500),
        ("Заемные средства", 2000, 1800),
        ("Денежный поток от операционной деятельности", 300, 250),
    ]
    for row in rows:
        ws.append(row)
    out = BytesIO()
    wb.save(out)
    wb.close()
    return out.getvalue()


def mapping():
    issuer = IssuerIdentity(
        inn="7736050003", legal_name="ПАО Газпром",
        evidence_url="https://www.nalog.gov.ru/example",
        evidence_sha256="a" * 64, verified_at=NOW,
        verification_method="official_registry",
    )
    return InstrumentIssuerMapping("GAZP", "RU0007661625", 1234, issuer)


class DisclosureClient:
    def __init__(self, documents, snapshot):
        self.documents = documents
        self.snapshot = snapshot
        self.requested_inn = []

    def list_documents(self, inn):
        self.requested_inn.append(inn)
        return self.documents

    def download_snapshot(self, url):
        return self.snapshot


class DisclosureIngestionTests(unittest.TestCase):
    def make_client(self, *, title="Годовой отчет МСФО за 2025 год",
                    published=date(2026, 3, 1), content=None):
        document = DisclosureDocument(
            issuer_name="ПАО Газпром", section="Годовые отчеты",
            title=title, published_on=published, publication_precision="date",
            source_page_url="https://www.disclosure.ru/issuer/7736050003/",
            document_url="https://www.disclosure.ru/issuer/GetFileMD5?md5=abc",
        )
        payload = content if content is not None else annual_workbook()
        snapshot = DocumentSnapshot(
            source_url=document.document_url,
            retrieved_at=datetime(2026, 3, 2, tzinfo=timezone.utc),
            content_sha256=sha256(payload).hexdigest(), content=payload,
        )
        return DisclosureClient([document], snapshot)

    def test_promotes_only_complete_consistent_annual_xlsx_to_statement(self):
        client = self.make_client()
        result = ingest_disclosure_statements([mapping()], client, decision_at=NOW)
        self.assertEqual(len(result), 1)
        statement = result[0]
        self.assertEqual(statement.instrument, "GAZP")
        self.assertEqual(statement.issuer_id, "7736050003")
        self.assertEqual(statement.statement_type, "IFRS")
        self.assertEqual(statement.metrics["revenue"].as_tuple().digits, (1, 2, 0, 0))
        self.assertEqual(statement.metrics["operating_cash_flow"].as_tuple().digits, (3, 0, 0))
        self.assertEqual(statement.currency, "RUB")
        self.assertEqual(statement.unit, "million")
        self.assertTrue(statement.eligible_at(NOW))
        self.assertEqual(client.requested_inn, ["7736050003"])

    def test_ignores_non_financial_or_unknown_basis_disclosures(self):
        client = self.make_client(title="Годовой отчет за 2025 год")
        self.assertEqual(ingest_disclosure_statements([mapping()], client, decision_at=NOW), ())

    def test_rejects_disclosure_published_after_decision_time(self):
        client = self.make_client(published=date(2026, 12, 20))
        self.assertEqual(ingest_disclosure_statements([mapping()], client, decision_at=NOW), ())

    def test_pdf_or_non_xlsx_document_is_not_promoted(self):
        client = self.make_client(content=b"%PDF-1.7 placeholder")
        self.assertEqual(ingest_disclosure_statements([mapping()], client, decision_at=NOW), ())

    def test_incomplete_metric_set_is_not_promoted(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "Отчетность, млн руб."
        ws.append(["Показатель", "2025 год"])
        ws.append(["Выручка", 1200])
        ws.append(["Чистая прибыль", 120])
        out = BytesIO()
        wb.save(out)
        wb.close()
        client = self.make_client(content=out.getvalue())
        self.assertEqual(ingest_disclosure_statements([mapping()], client, decision_at=NOW), ())


if __name__ == "__main__":
    unittest.main()
