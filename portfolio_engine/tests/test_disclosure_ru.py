import unittest
from hashlib import sha256
from datetime import date
from unittest.mock import Mock

from portfolio_engine.fundamentals.disclosure_ru import (
    DisclosureIssuerNotFoundError, DisclosureRuClient, parse_issuer_index,
)


FIXTURE = """
<html><body>
<p align="center"><b>ПАО ТЕСТ</b></p>
<b><u>Годовые отчеты ПАО ТЕСТ:</u></b>
<table class="doctable">
<tr><td>№</td><td>Вид документа (информации)</td>
<td>Дата наступления основания для опубликования</td>
<td>Дата опубликования на сайте в сети Интернет</td><td>Текст документа</td></tr>
<tr><td>1.</td><td>Годовой отчет за 2024 год</td><td>31.12.2024</td>
<td>14.05.2025</td><td><a href="/issuer/GetFileMD5?md5=abc123">СКАЧАТЬ</a></td></tr>
<tr><td>2.</td><td>Годовой отчет за 2023 год</td><td>31.12.2023</td>
<td>27.04.2024</td><td><a href="https://www.disclosure.ru/issuer/GetFileMD5?md5=def456">СКАЧАТЬ</a></td></tr>
</table>
<b><u>Общая информация:</u></b>
<table class="doctable">
<tr><td>№</td><td>Вид документа</td><td>Дата опубликования на сайте в сети Интернет</td><td>Текст</td></tr>
<tr><td>1.</td><td>Устав в новой редакции</td><td>02.02.2025</td>
<td><a href="/issuer/GetFileMD5?md5=ghi789">СКАЧАТЬ</a></td></tr>
</table>
</body></html>
"""


class DisclosureParserTests(unittest.TestCase):
    def _response(self, chunks, headers=None, status=200, url="https://www.disclosure.ru/issuer/GetFileMD5?md5=abc123"):
        response = Mock()
        response.status_code = status
        response.url = url
        response.headers = headers or {}
        response.iter_content.return_value = chunks
        return response

    def test_extracts_publication_date_separately_from_trigger_date(self):
        docs = parse_issuer_index(FIXTURE, "https://www.disclosure.ru/issuer/1234567890/")
        self.assertEqual(len(docs), 3)
        annual = docs[0]
        self.assertEqual(annual.issuer_name, "ПАО ТЕСТ")
        self.assertEqual(annual.published_on, date(2025, 5, 14))
        self.assertEqual(annual.trigger_on, date(2024, 12, 31))
        self.assertEqual(annual.publication_precision, "date")
        self.assertEqual(annual.document_url, "https://www.disclosure.ru/issuer/GetFileMD5?md5=abc123")

    def test_supports_four_column_table_without_trigger_date(self):
        docs = parse_issuer_index(FIXTURE, "https://www.disclosure.ru/issuer/1234567890/")
        self.assertIsNone(docs[2].trigger_on)
        self.assertEqual(docs[2].published_on, date(2025, 2, 2))

    def test_invalid_inn_rejected_before_network(self):
        session = Mock()
        with self.assertRaises(ValueError):
            DisclosureRuClient(session=session).list_documents("SBER")
        session.get.assert_not_called()

    def test_download_snapshot_hashes_original_bytes(self):
        session = Mock()
        response = self._response([b"pdfdata"], {"Content-Length": "7"})
        session.get.return_value = response
        snapshot = DisclosureRuClient(session=session).download_snapshot(
            "https://www.disclosure.ru/issuer/GetFileMD5?md5=abc123"
        )
        self.assertEqual(snapshot.content, b"pdfdata")
        self.assertEqual(snapshot.content_sha256, sha256(b"pdfdata").hexdigest())
        self.assertIsNotNone(snapshot.retrieved_at.tzinfo)
        session.get.assert_called_once_with(
            "https://www.disclosure.ru/issuer/GetFileMD5?md5=abc123",
            timeout=20.0, stream=True, allow_redirects=False,
        )
        response.close.assert_called_once()

    def test_download_rejects_non_official_host_before_network(self):
        session = Mock()
        client = DisclosureRuClient(session=session)
        with self.assertRaises(ValueError):
            client.download_snapshot("https://example.com/report.pdf")
        session.get.assert_not_called()

    def test_download_rejects_redirect_without_following_it(self):
        session = Mock()
        response = self._response([], status=302)
        response.headers = {"Location": "https://attacker.example/file"}
        session.get.return_value = response
        with self.assertRaisesRegex(ValueError, "redirects are not followed"):
            DisclosureRuClient(session=session).download_snapshot(
                "https://www.disclosure.ru/issuer/GetFileMD5?md5=abc123"
            )
        response.close.assert_called_once()

    def test_download_rejects_unexpected_final_host(self):
        session = Mock()
        response = self._response([b"payload"], url="https://attacker.example/file")
        session.get.return_value = response
        with self.assertRaisesRegex(ValueError, "outside the official host"):
            DisclosureRuClient(session=session).download_snapshot(
                "https://www.disclosure.ru/issuer/GetFileMD5?md5=abc123"
            )

    def test_download_enforces_streamed_size_limit(self):
        session = Mock()
        response = self._response([b"1234", b"5678"])
        session.get.return_value = response
        client = DisclosureRuClient(session=session, max_document_bytes=5)
        with self.assertRaisesRegex(ValueError, "size limit"):
            client.download_snapshot("https://www.disclosure.ru/issuer/GetFileMD5?md5=abc123")
        response.close.assert_called_once()

    def test_missing_issuer_is_reported_as_specific_source_limitation(self):
        with self.assertRaises(DisclosureIssuerNotFoundError):
            parse_issuer_index(
                "<html>нет такого эмитента</html>",
                "https://www.disclosure.ru/issuer/1234567890/",
            )

    def test_empty_or_changed_markup_fails_closed(self):
        with self.assertRaises(ValueError):
            parse_issuer_index("<html>unexpected page</html>", "https://www.disclosure.ru/issuer/1234567890/")


if __name__ == "__main__":
    unittest.main()
