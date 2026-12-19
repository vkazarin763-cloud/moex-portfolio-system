import unittest
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from unittest.mock import Mock
from zipfile import ZipFile

from openpyxl import Workbook

from portfolio_engine.fundamentals.interfax_disclosure import (
    InterfaxAnnualDocument,
    InterfaxArchiveSnapshot,
    InterfaxDisclosureClient,
    ingest_interfax_statements,
    parse_interfax_annual_index,
)
from portfolio_engine.fundamentals.issuer_mapping import InstrumentIssuerMapping, IssuerIdentity


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
INDEX_HTML = """
<html><body>
<h2>ПАО "ЛУКОЙЛ"</h2>
<table>
<tr><th>№</th><th>Тип документа</th><th>Отчетный период</th>
<th>Дата наступления основания для опубликования на сайте</th>
<th>Дата размещения</th><th>Файл</th></tr>
<tr><td>1</td><td>Годовая бухгалтерская отчетность (все формы)</td>
<td>2025</td><td>19.03.2026</td><td>20.03.2026</td>
<td><a href="/portal/FileLoad.ashx?Fileid=1915678">zip</a></td></tr>
<tr><td>2</td><td>Годовая бухгалтерская отчетность (все формы)</td>
<td>2024</td><td>23.03.2025</td><td>24.03.2025</td>
<td><a href="/portal/FileLoad.ashx?Fileid=1870249">zip</a></td></tr>
<tr><td>3</td><td>Промежуточная бухгалтерская отчетность (все формы)</td>
<td>2025, 6 месяцев</td><td>28.08.2025</td><td>29.08.2025</td>
<td><a href="/portal/FileLoad.ashx?Fileid=1234567">zip</a></td></tr>
</table>
</body></html>
"""


def make_xlsx_zip():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Отчетность"
    rows = [
        ("Единица измерения: тыс. руб.", None, 2025, 2024),
        ("Выручка", 2110, 1000, 900),
        ("Чистая прибыль", 2400, 100, 90),
        ("Баланс", 1600, 2000, 1800),
        ("Капитал и резервы", 1300, 1000, 900),
        ("Долгосрочные заемные средства", 1410, 100, 120),
        ("Краткосрочные заемные средства", 1510, 200, 180),
        ("Сальдо денежных потоков от текущих операций", 4100, 120, 110),
    ]
    for row in rows:
        sheet.append(row)
    xlsx = BytesIO()
    workbook.save(xlsx)
    workbook.close()
    archive = BytesIO()
    with ZipFile(archive, "w") as zipped:
        zipped.writestr("annual_report.xlsx", xlsx.getvalue())
    return archive.getvalue()


class FakeInterfaxClient:
    def __init__(self, document, snapshot):
        self.document = document
        self.snapshot = snapshot

    def list_annual_documents(self, company_id, expected_company_title, *, reporting_basis="RAS"):
        return (self.document,)

    def download_archive(self, document):
        return self.snapshot


class InterfaxDisclosureTests(unittest.TestCase):
    def setUp(self):
        issuer = IssuerIdentity(
            inn="7708004767",
            legal_name='Публичное акционерное общество "Нефтяная компания "ЛУКОЙЛ"',
            evidence_url="https://bo.nalog.gov.ru/organizations-card/6681478",
            evidence_sha256="a" * 64,
            verified_at=NOW,
            verification_method="official_registry",
        )
        self.mapping = InstrumentIssuerMapping(
            "LKOH", "RU0009024277", 770, issuer,
            disclosure_company_id=17,
            disclosure_company_title='ПАО "ЛУКОЙЛ"',
        )
        self.page_url = "https://www.e-disclosure.ru/portal/files.aspx?id=17&type=3"

    def test_parse_annual_ras_documents_and_publication_dates(self):
        documents = parse_interfax_annual_index(
            INDEX_HTML, self.page_url, company_id=17,
            expected_company_title='ПАО "ЛУКОЙЛ"', reporting_basis="RAS",
        )
        self.assertEqual([item.reporting_year for item in documents], [2025, 2024])
        self.assertIn("Fileid=1915678", documents[0].document_url)
        self.assertEqual(documents[0].published_at.date().isoformat(), "2026-03-20")

    def test_wrong_company_title_and_wrong_download_host_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "title does not match"):
            parse_interfax_annual_index(
                INDEX_HTML, self.page_url, company_id=17,
                expected_company_title="ПАО Другая компания",
            )
        bad_html = INDEX_HTML.replace(
            "/portal/FileLoad.ashx?Fileid=1915678",
            "https://example.com/portal/FileLoad.ashx?Fileid=1915678",
        )
        docs = parse_interfax_annual_index(
            bad_html, self.page_url, company_id=17,
            expected_company_title='ПАО "ЛУКОЙЛ"',
        )
        self.assertEqual([item.reporting_year for item in docs], [2024])

    def test_zip_xlsx_ingestion_builds_complete_annual_statement(self):
        archive = make_xlsx_zip()
        document = InterfaxAnnualDocument(
            company_id=17,
            company_title='ПАО "ЛУКОЙЛ"',
            reporting_year=2025,
            reporting_basis="RAS",
            document_type="Годовая бухгалтерская отчетность (все формы)",
            published_on=datetime(2026, 3, 20),
            source_page_url=self.page_url,
            document_url="https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1915678",
        )
        snapshot = InterfaxArchiveSnapshot(
            source_url=document.document_url,
            retrieval_url=document.document_url,
            retrieved_at=NOW,
            content_sha256=sha256(archive).hexdigest(),
            content=archive,
        )
        statements = ingest_interfax_statements(
            (self.mapping,), FakeInterfaxClient(document, snapshot),
            decision_at=NOW,
        )
        self.assertEqual(len(statements), 1)
        statement = statements[0]
        self.assertEqual(statement.period_end.year, 2026)
        self.assertEqual(statement.metrics["revenue"], 1000)
        self.assertEqual(statement.metrics["net_income"], 100)
        self.assertEqual(statement.metrics["total_debt"], 300)
        self.assertEqual(statement.metrics["operating_cash_flow"], 120)
        self.assertEqual(statement.currency, "RUB")
        self.assertEqual(statement.unit, "thousand")
        self.assertEqual(statement.source_hash, snapshot.content_sha256)

    def test_download_rejects_non_official_file_url_before_network(self):
        session = Mock()
        client = InterfaxDisclosureClient(session=session)
        document = InterfaxAnnualDocument(
            17, 'ПАО "ЛУКОЙЛ"', 2025, "RAS",
            "Годовая бухгалтерская отчетность (все формы)",
            datetime(2026, 3, 20),
            self.page_url,
            "https://example.com/portal/FileLoad.ashx?Fileid=123",
        )
        with self.assertRaisesRegex(ValueError, "official FileLoad"):
            client.download_archive(document)
        session.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
