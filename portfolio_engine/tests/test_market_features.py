import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from portfolio_engine.data.market_features import MarketFeatureError, build_downside_snapshot
from portfolio_engine.data.moex_iss import MoexDailyCandle, MoexQuote


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def candles(base="100", *, volume="1000"):
    result = []
    start = D(base)
    for i in range(21):
        day = datetime(2026, 11, 18, tzinfo=timezone.utc) + timedelta(days=i)
        close = start + D(i)
        result.append(MoexDailyCandle(
            begin=day, end=day + timedelta(hours=8),
            open=close, high=close + D("2"), low=close - D("1"),
            close=close, volume=D(volume), value=None))
    return tuple(result)


def quote(secid, last, *, observed=NOW):
    return MoexQuote(secid, "TQBR", D(last), D(last) - D("0.1"),
                     D(last) + D("0.1"), observed.isoformat(), observed)


class MarketFeatureTests(unittest.TestCase):
    def test_builds_returns_volume_and_drawdown_reference(self):
        share = candles()
        benchmark = candles("200", volume="2000")
        result = build_downside_snapshot(
            "SBER", share, quote("SBER", "110"),
            benchmark, quote("IMOEX", "220"), as_of=NOW)
        self.assertEqual(result.return_20d_pct, D("10"))
        self.assertGreater(result.return_5d_pct, 0)
        self.assertEqual(result.volume_ratio_20d, D("1"))
        self.assertEqual(result.peak_20d, D("122"))
        self.assertEqual(result.benchmark_return_20d_pct, D("10"))
        self.assertFalse(result.negative_news_catalyst)

    def test_requires_21_aligned_sessions(self):
        with self.assertRaises(MarketFeatureError):
            build_downside_snapshot(
                "SBER", candles()[:-1], quote("SBER", "110"),
                candles(), quote("IMOEX", "220"), as_of=NOW)

    def test_stale_benchmark_quote_fails_closed(self):
        stale = NOW - timedelta(minutes=10)
        with self.assertRaises(MarketFeatureError):
            build_downside_snapshot(
                "SBER", candles(), quote("SBER", "110"),
                candles("200"), quote("IMOEX", "220", observed=stale),
                as_of=NOW)

    def test_missing_share_spread_fails_closed(self):
        no_spread = MoexQuote("SBER", "TQBR", D("110"), None, None, None, NOW)
        with self.assertRaises(MarketFeatureError):
            build_downside_snapshot(
                "SBER", candles(), no_spread,
                candles("200"), quote("IMOEX", "220"), as_of=NOW)


if __name__ == "__main__":
    unittest.main()
