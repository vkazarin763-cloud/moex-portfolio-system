import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from portfolio_engine.data.finam_news import FinamNewsEvent
from portfolio_engine.data.moex_iss import MoexDailyCandle, MoexQuote, MoexShare
from portfolio_engine.research_runner import (
    run_fundamental_research_cycle, run_news_catalyst_downside_cycle,
)
from portfolio_engine.fundamentals.issuer_mapping import InstrumentIssuerMapping, IssuerIdentity
from portfolio_engine.fundamentals.statements import FinancialStatement


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def candles(*, declining=False, volume="1000"):
    result = []
    for i in range(21):
        day = datetime(2026, 11, 18, tzinfo=timezone.utc) + timedelta(days=i)
        close = D("200") - D(i * 5) if declining else D("200")
        daily_volume = D("2000") if i == 20 else D(volume)
        result.append(MoexDailyCandle(
            begin=day, end=day + timedelta(hours=8),
            open=close, high=close + D("2"), low=close - D("1"),
            close=close, volume=daily_volume, value=None))
    return tuple(result)


class FakeMarket:
    def __init__(self):
        self.shares = (
            MoexShare("SBER", "Sber", "", "", None, "TQBR", "shares", "stock", 10, "RUB", 1),
            MoexShare("BAD4", "Level 4", "", "", None, "TQBR", "shares", "stock", 10, "RUB", 4),
            MoexShare("NOLOT", "No lot", "", "", None, "TQBR", "shares", "stock", None, "RUB", 1),
        )
    def search_shares(self, query="", *, limit=100):
        return self.shares[:limit]
    def get_daily_candles(self, secid, *, date_from, date_till, market="shares",
                          limit=100, max_pages=20):
        if market == "index":
            return candles()
        return candles(declining=(secid == "SBER"))
    def get_share_quote(self, secid, boardid):
        price = D("100") if secid == "SBER" else D("200")
        return MoexQuote(secid, boardid, price, price-D("0.1"), price+D("0.1"),
                         NOW.isoformat(), NOW)


class FakeNews:
    def get_all_news_history(self, start, end, **kwargs):
        return (FinamNewsEvent(
            7, 1, "finam", "Negative catalyst", "details",
            NOW-timedelta(hours=2), NOW-timedelta(hours=1),
            "https://news.example/7", "ru", ("SBER",), False, 1),)


class FakeStore:
    def __init__(self):
        self.saved = []
    def save_if_new(self, trade, *, evidence_keys=()):
        self.saved.append((trade, evidence_keys))
        return True


class ResearchRunnerTests(unittest.TestCase):
    def test_listing_filter_and_dry_run_do_not_persist(self):
        result = run_news_catalyst_downside_cycle(
            FakeMarket(), FakeNews(), decision_at=NOW, date_from="2026-10-01",
            date_till="2026-12-18", persist=False)
        self.assertEqual(result.scanned_shares, 3)
        self.assertEqual(result.listing_filtered_shares, 1)
        self.assertEqual(result.proposed_trades, 1)
        self.assertEqual(result.persisted_trades, 0)

    def test_persistence_requires_explicit_flag_and_store(self):
        store = FakeStore()
        result = run_news_catalyst_downside_cycle(
            FakeMarket(), FakeNews(), decision_at=NOW, date_from="2026-10-01",
            date_till="2026-12-18", persist=True, trade_store=store)
        self.assertEqual(result.persisted_trades, 1)
        self.assertEqual(len(store.saved), 1)
        self.assertEqual(store.saved[0][0].instrument, "SBER")

    def test_disclosure_failure_is_reported_without_aborting_fundamental_scan(self):
        class BrokenInterfax:
            def list_annual_documents(self, company_id, company_title, *, reporting_basis="RAS"):
                raise ValueError("disclosure portal unavailable")

        issuer = IssuerIdentity(
            inn="7736050003", legal_name="ПАО Газпром",
            evidence_url="https://bo.nalog.gov.ru/organizations-card/6622458",
            evidence_sha256="a" * 64,
            verified_at=NOW,
            verification_method="official_registry",
        )
        mapping = InstrumentIssuerMapping(
            "GAZP", "RU0007661625", 711, issuer,
            disclosure_company_id=934,
            disclosure_company_title='ПАО "Газпром"',
        )
        result = run_fundamental_research_cycle(
            FakeMarket(), FakeNews(), decision_at=NOW,
            issuer_mappings=(mapping,), interfax_client=BrokenInterfax(),
        )
        self.assertEqual(result.issuer_reports_attempted, 1)
        self.assertEqual(result.financial_statements_ingested, 0)
        self.assertEqual(result.financial_ingestion_errors, ("GAZP:ValueError:disclosure portal unavailable",))
        self.assertEqual(result.fundamental_assessed, 1)

    def test_fundamental_decision_time_moves_after_retrieval_and_bank_is_not_industrial_scored(self):
        retrieved = NOW + timedelta(hours=1)
        def annual(year):
            return FinancialStatement(
                issuer_id="7707083893",
                instrument="SBER",
                statement_type="RAS",
                period_start=datetime(year, 1, 1, tzinfo=timezone.utc),
                period_end=datetime(year + 1, 1, 1, tzinfo=timezone.utc),
                published_at=retrieved,
                retrieved_at=retrieved,
                currency="RUB",
                unit="thousand",
                metrics={
                    "revenue": D("1000"), "net_income": D("100"),
                    "total_assets": D("2000"), "equity": D("1000"),
                    "total_debt": D("300"), "operating_cash_flow": D("120"),
                },
                source_url="https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=123",
                source_hash="c" * 64,
            )

        issuer = IssuerIdentity(
            inn="7707083893", legal_name="ПАО Сбербанк",
            evidence_url="https://www.nalog.gov.ru/example",
            evidence_sha256="a" * 64, verified_at=NOW,
            verification_method="official_registry",
        )
        mapping = InstrumentIssuerMapping(
            "SBER", "RU0009029540", 484, issuer,
            disclosure_company_id=3043,
            disclosure_company_title="ПАО Сбербанк",
            scoring_profile="bank",
        )
        class EmptyInterfax:
            def list_annual_documents(self, company_id, company_title, *, reporting_basis="RAS"):
                return ()

        result = run_fundamental_research_cycle(
            FakeMarket(), FakeNews(), decision_at=NOW,
            statements_by_instrument={"SBER": (annual(2024), annual(2025))},
            issuer_mappings=(mapping,), interfax_client=EmptyInterfax(),
        )
        self.assertEqual(result.fundamental_analysis_at, retrieved)
        self.assertEqual(result.assessments[0].status, "ready_for_fundamental_scoring")
        self.assertEqual(result.quality_scores[0].status, "sector_specific_model_required")
        self.assertEqual(result.fundamental_scored, 0)

    def test_persist_true_without_store_is_rejected(self):
        with self.assertRaises(ValueError):
            run_news_catalyst_downside_cycle(
                FakeMarket(), FakeNews(), decision_at=NOW, date_from="2026-10-01",
                date_till="2026-12-18", persist=True)


if __name__ == "__main__":
    unittest.main()
