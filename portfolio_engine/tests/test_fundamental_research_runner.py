import unittest
from datetime import datetime, timedelta, timezone

from portfolio_engine.data.moex_iss import MoexShare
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
        self.assertEqual(news.interval[0], NOW - timedelta(days=30))

    def test_invalid_max_shares_is_rejected(self):
        with self.assertRaises(ValueError):
            run_fundamental_research_cycle(
                MarketWithoutQuoteAPI(), NewsReader(), decision_at=NOW,
                max_shares=501,
            )


if __name__ == "__main__":
    unittest.main()
