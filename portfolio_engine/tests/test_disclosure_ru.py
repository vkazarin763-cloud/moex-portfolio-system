import unittest
from datetime import date
from unittest.mock import Mock

from portfolio_engine.fundamentals.disclosure_ru import (
    DisclosureRuClient, parse_issuer_index,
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
        client = DisclosureRuClient(session=Mock())
        with self.assertRaises(ValueError):
            client.list_documents("SBER")

    def test_empty_or_changed_markup_fails_closed(self):
        with self.assertRaises(ValueError):
            parse_issuer_index("<html>нет такого эмитента</html>", "https://www.disclosure.ru/issuer/1234567890/")


if __name__ == "__main__":
    unittest.main()
