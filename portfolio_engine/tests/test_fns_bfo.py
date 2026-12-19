import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import Mock

from portfolio_engine.fundamentals.fns_bfo import (
    FNSBFOClient, parse_fns_bfo_text,
)
from portfolio_engine.fundamentals.issuer_mapping import InstrumentIssuerMapping, IssuerIdentity


TEXT = """
Дата формирования информации 19.12.2026
Публичное акционерное общество "Нефтяная компания "ЛУКОЙЛ"
ИНН 7708004767
Бухгалтерский баланс
На 31 декабря 2025 г.
Баланс (актив) 1600  2 724 370 748  2 863 934 119  2 699 920 590
Капитал и резервы 1300  1 110 183 683  1 339 944 216  1 308 073 225
Заемные средства 1410  62 480 604  113 319 179  99 955 099
Заемные средства 1510  708 222 745  573 977 529  571 757 876
Отчет о финансовых результатах
За 2025 г.
Выручка 2110  3 453 224 535  3 046 943 699
Чистая прибыль 2400  403 734 771  732 516 214
Отчет об изменениях капитала
За 2025 г.
Отчет о движении денежных средств
За 2025 г.
Сальдо денежных потоков от текущих операций 4100  2 262 748 444  3 405 522 870
Аудиторское заключение
"""


class FNSBFOTests(unittest.TestCase):
    def setUp(self):
        issuer = IssuerIdentity(
            inn="7708004767",
            legal_name='Публичное акционерное общество "Нефтяная компания "ЛУКОЙЛ"',
            evidence_url="https://bo.nalog.gov.ru/organizations-card/6681478",
            evidence_sha256="a" * 64,
            verified_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
            verification_method="official_registry",
        )
        self.mapping = InstrumentIssuerMapping(
            "LKOH", "RU0009024277", 770, issuer,
        )
        self.url = "https://bo.nalog.gov.ru/download/bfo/pdf/54723849"
        self.retrieved = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
        self.decision = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)

    def test_extracts_two_comparable_annual_statements(self):
        statements = parse_fns_bfo_text(
            TEXT, self.mapping, source_url=self.url, source_hash="b" * 64,
            retrieved_at=self.retrieved, decision_at=self.decision,
        )
        self.assertEqual(len(statements), 2)
        current, previous = statements
        self.assertEqual(current.period_end.year, 2026)
        self.assertEqual(previous.period_end.year, 2025)
        self.assertEqual(current.metrics["revenue"], Decimal("3453224535"))
        self.assertEqual(current.metrics["net_income"], Decimal("403734771"))
        self.assertEqual(current.metrics["total_assets"], Decimal("2724370748"))
        self.assertEqual(current.metrics["equity"], Decimal("1110183683"))
        self.assertEqual(current.metrics["total_debt"], Decimal("770703349"))
        self.assertEqual(current.metrics["operating_cash_flow"], Decimal("2262748444"))
        self.assertEqual(current.currency, "RUB")
        self.assertEqual(current.unit, "thousand_RUB")
        self.assertEqual(current.published_at.date().isoformat(), "2026-12-19")

    def test_same_day_export_uses_exact_first_observed_timestamp(self):
        same_day = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
        statements = parse_fns_bfo_text(
            TEXT, self.mapping, source_url=self.url, source_hash="b" * 64,
            retrieved_at=same_day, decision_at=same_day,
        )
        self.assertEqual(statements[0].published_at, same_day)
        self.assertEqual(statements[0].retrieved_at, same_day)

    def test_future_export_date_is_rejected(self):
        retrieval_before_export = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "later than retrieval date"):
            parse_fns_bfo_text(
                TEXT.replace("19.12.2026", "20.12.2026"), self.mapping,
                source_url=self.url, source_hash="b" * 64,
                retrieved_at=retrieval_before_export, decision_at=retrieval_before_export,
            )

    def test_wrong_issuer_in_pdf_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "INN does not match"):
            parse_fns_bfo_text(
                TEXT.replace("7708004767", "7708004768"), self.mapping,
                source_url=self.url, source_hash="b" * 64,
                retrieved_at=self.retrieved, decision_at=self.decision,
            )

    def test_403_uses_reader_fallback_and_keeps_both_urls(self):
        session = Mock()
        blocked = Mock()
        blocked.status_code = 403
        reader = Mock()
        reader.status_code = 200
        reader.json.return_value = {"data": {"content": TEXT}}
        session.get.side_effect = [blocked, reader]
        snapshot = FNSBFOClient(session=session).download_report(self.url)
        self.assertEqual(snapshot.content_type, "text/markdown")
        self.assertEqual(snapshot.source_url, self.url)
        self.assertEqual(
            snapshot.retrieval_url,
            "https://r.jina.ai/" + self.url,
        )
        self.assertEqual(snapshot.content, TEXT.encode("utf-8"))
        blocked.close.assert_called_once()
        reader.close.assert_called_once()

    def test_invalid_fns_report_url_rejected_before_network(self):
        session = Mock()
        with self.assertRaisesRegex(ValueError, "official report PDF"):
            FNSBFOClient(session=session).download_report("https://example.com/report.pdf")
        session.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
