import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from portfolio_engine.fundamentals import issuer_document_collector as c


class CollectorTests(unittest.TestCase):
    def test_catalog_and_source_allowlist(self):
        items=c.load_catalog()
        self.assertGreaterEqual(len(items),11)
        self.assertEqual(len(next(x for x in items if x["ticker"]=="HYDR")["sources"]),2)
        for url in ("http://www.novatek.ru/a.pdf","https://example.com/a.pdf",
                    "https://storage.yandexcloud.net/other/a.pdf",
                    "https://user@www.novatek.ru/a.pdf"):
            with self.assertRaises(ValueError):
                c.validate_url(url)

    def test_text_format_hints_are_not_ifrs_classification(self):
        self.assertEqual(c.classify_text_counts([0,5]),"image_or_textless")
        self.assertEqual(c.classify_text_counts([200,0]),"mixed_text_and_textless")
        self.assertEqual(c.classify_text_counts([200,300]),"text")

    def test_source_fallback_and_hash(self):
        issuer={"ticker":"HYDR","sources":[
            {"url":"https://ar2025.rushydro.ru/missing.pdf"},
            {"url":"https://ar2025.rushydro.ru/downloads/book/App6.pdf"}]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(c,"fetch_bytes",side_effect=[RuntimeError("HTTP 404"),b"%PDF-example"]), patch.object(c,"inspect_pdf",return_value=(2,(0,100),"mixed_text_and_textless")):
            snapshot,attempts=c.collect_one(issuer,Path(tmp))
            self.assertEqual(snapshot.content,b"%PDF-example")
            self.assertEqual(snapshot.digest,c.sha256(snapshot.content).hexdigest())
            self.assertEqual(Path(snapshot.file_path).read_bytes(),snapshot.content)
            self.assertEqual([x["status"] for x in attempts],["failed","downloaded"])

    def test_duplicate_ticker_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"catalog.json"
            row={"ticker":"PHOR","sources":[{"url":"https://ar2025.phosagro.ru/a.pdf","kind":"financial_statements"}]}
            p.write_text(json.dumps({"schema_version":1,"reporting_year":2025,"issuers":[row,row]}))
            with self.assertRaises(ValueError):
                c.load_catalog(p)

    def test_exact_annual_index_match(self):
        source={"url":"https://ir.yandex.ru/MKPAO/financials",
                "label":"Консолидированная финансовая отчётность за 2025 год",
                "document_hosts":["yastatic.net"]}
        html='<a href="https://yastatic.net/s3/ir-docs/q2.pdf">Промежуточная консолидированная финансовая отчётность за 2025 год</a><a href="https://yastatic.net/s3/ir-docs/fy.pdf">Консолидированная <span>финансовая отчетность</span> за 2025 год</a>'
        self.assertEqual(c.discover_pdf(html,source),"https://yastatic.net/s3/ir-docs/fy.pdf")
        with self.assertRaises(ValueError):
            c.discover_pdf(html+'<a href="https://yastatic.net/s3/ir-docs/other.pdf">Консолидированная финансовая отчётность за 2025 год</a>',source)

    def test_index_rejects_unapproved_link(self):
        source={"url":"https://ir.yandex.ru/MKPAO/financials",
                "label":"Годовая отчетность 2025","document_hosts":["yastatic.net"]}
        for url in ("https://evil.example/report.pdf","https://yastatic.net/other/report.pdf","http://yastatic.net/s3/ir-docs/report.pdf"):
            with self.assertRaises(ValueError):
                c.discover_pdf(f'<a href="{url}">Годовая отчетность 2025</a>',source)
