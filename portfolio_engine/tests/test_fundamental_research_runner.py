import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from unittest.mock import patch

from portfolio_engine.data.moex_iss import MoexShare
from portfolio_engine.fundamentals.issuer_mapping import IssuerIdentity, InstrumentIssuerMapping
from portfolio_engine.fundamentals.statements import FinancialStatement
from portfolio_engine.execution.finam_readonly import FinamNewsPageLimitError
from portfolio_engine.research_runner import run_fundamental_research_cycle


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


class MarketWithoutQuoteAPI:
    def search_shares(self, query="", *, limit=100):
        return (
            MoexShare("SBER", "Sber", "", "", None, "TQBR", "shares", "stock", 10, "RUB", 1),
            MoexShare("BAD4", "Level 4", "", "", None, "TQBR", "shares", "stock", 10, "RUB", 4),
        )


class NewsReader:
    def get_all_news_history(self, start, end, **kwargs):
        self.interval = (start, end)
        return (object(), object())


class QuoteIndependentRunnerTests(unittest.TestCase):
    def test_weekend_fundamental_scan_does_not_call_quote_or_candle_methods(self):
        news = NewsReader()
        result = run_fundamental_research_cycle(
            MarketWithoutQuoteAPI(), news, decision_at=NOW,
            max_shares=10,
        )
        self.assertEqual(result.scanned_shares, 2)
        self.assertEqual(result.listing_filtered_shares, 1)
        self.assertEqual(result.fundamental_assessed, 1)
        self.assertEqual(result.fundamental_candidates, 0)
        self.assertEqual(result.insufficient_fundamental_data, 1)
        self.assertEqual(result.news_events_fetched, 2)
        self.assertEqual(result.execution_ready, 0)
        self.assertEqual(result.execution_blocked, 1)
        self.assertIn("execution_gate_not_run_in_research_cycle",
                      result.execution_blocked_reasons)
        self.assertEqual(news.interval[0], NOW - timedelta(days=7))

    def test_partial_news_does_not_stop_fundamental_scan_and_is_flagged(self):
        class PartialNewsReader:
            def get_all_news_history(self, start, end, **kwargs):
                raise FinamNewsPageLimitError((object(), object()), 20)

        result = run_fundamental_research_cycle(
            MarketWithoutQuoteAPI(), PartialNewsReader(), decision_at=NOW,
        )
        self.assertEqual(result.news_events_fetched, 2)
        self.assertFalse(result.news_history_complete)
        self.assertEqual(result.news_history_warning, "page_limit_reached_after_20_pages")
        self.assertEqual(result.fundamental_assessed, 1)
        self.assertEqual(result.insufficient_fundamental_data, 1)

    def test_verified_disclosure_ingestion_is_wired_into_runner(self):
        issuer = IssuerIdentity(
            inn="7736050003", legal_name="ПАО Тест",
            evidence_url="https://www.nalog.gov.ru/example",
            evidence_sha256="a" * 64, verified_at=NOW,
            verification_method="official_registry",
        )
        mapping = InstrumentIssuerMapping(
            "SBER", "", None, issuer,
            disclosure_company_id=3043,
            disclosure_company_title="ПАО Сбербанк",
        )
        financials = FinancialStatement(
            issuer_id=issuer.inn, instrument="SBER", statement_type="RAS",
            period_start=datetime(2025, 1, 1, tzinfo=timezone.utc),
            period_end=datetime(2026, 1, 1, tzinfo=timezone.utc),
            published_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
            retrieved_at=datetime(2026, 3, 2, tzinfo=timezone.utc),
            currency="RUB", unit="million",
            metrics={
                "revenue": D("100"), "net_income": D("10"),
                "total_assets": D("200"), "equity": D("80"),
                "total_debt": D("40"), "operating_cash_flow": D("12"),
            },
            source_url="https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=123",
            source_hash="b" * 64,
        )
        previous_financials = FinancialStatement(
            issuer_id=issuer.inn, instrument="SBER", statement_type="IFRS",
            period_start=datetime(2024, 1, 1, tzinfo=timezone.utc),
            period_end=datetime(2025, 1, 1, tzinfo=timezone.utc),
            published_at=datetime(2025, 3, 1, tzinfo=timezone.utc),
            retrieved_at=datetime(2025, 3, 2, tzinfo=timezone.utc),
            currency="RUB", unit="million",
            metrics={
                "revenue": D("90"), "net_income": D("8"),
                "total_assets": D("180"), "equity": D("70"),
                "total_debt": D("45"), "operating_cash_flow": D("9"),
            },
            source_url="https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=124",
            source_hash="c" * 64,
        )
        client = object()
        with patch("portfolio_engine.research_runner.ingest_interfax_statements",
                   return_value=(previous_financials, financials)) as ingest:
            result = run_fundamental_research_cycle(
                MarketWithoutQuoteAPI(), NewsReader(), decision_at=NOW,
                issuer_mappings=(mapping,), interfax_client=client,
            )
        ingest.assert_called_once_with(
            (mapping,), client, decision_at=NOW,
            reporting_basis="RAS", max_annual_reports=2,
        )
        self.assertEqual(result.fundamental_evidence_complete, 1)
        self.assertEqual(result.fundamental_scored, 1)
        self.assertEqual(result.fundamental_candidates, 1)
        self.assertEqual(result.ranked_instruments, ("SBER",))
        self.assertEqual(result.insufficient_fundamental_data, 0)

    def test_invalid_max_shares_is_rejected(self):
        with self.assertRaises(ValueError):
            run_fundamental_research_cycle(
                MarketWithoutQuoteAPI(), NewsReader(), decision_at=NOW,
                max_shares=501,
            )


if __name__ == "__main__":
    unittest.main()
