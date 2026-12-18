import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from portfolio_engine.data.finam_news import FinamNewsEvent
from portfolio_engine.data.moex_iss import MoexDailyCandle, MoexQuote, MoexShare
from portfolio_engine.research_runner import run_news_catalyst_downside_cycle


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

    def test_persist_true_without_store_is_rejected(self):
        with self.assertRaises(ValueError):
            run_news_catalyst_downside_cycle(
                FakeMarket(), FakeNews(), decision_at=NOW, date_from="2026-10-01",
                date_till="2026-12-18", persist=True)


if __name__ == "__main__":
    unittest.main()
