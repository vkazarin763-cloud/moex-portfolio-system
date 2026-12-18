"""Build timestamp-safe downside features from MOEX daily candles and live quotes."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Sequence

from portfolio_engine.data.moex_iss import MoexDailyCandle, MoexQuote
from portfolio_engine.downside_screen import DownsideSnapshot


class MarketFeatureError(ValueError):
    """Insufficient, stale, misaligned or invalid market history."""


def build_downside_snapshot(
    secid: str,
    candles: Sequence[MoexDailyCandle],
    quote: MoexQuote,
    benchmark_candles: Sequence[MoexDailyCandle],
    benchmark_quote: MoexQuote,
    *,
    as_of: datetime,
    max_quote_age_seconds: int = 180,
) -> DownsideSnapshot:
    """Derive 5/20-session returns, drawdown reference and volume ratio.

    Requires 21 common completed sessions and two fresh, timestamped quotes.
    Missing sessions are never forward-filled. Fundamental/news flags are left
    false; the research cycle must independently supply point-in-time evidence.
    """
    if as_of.tzinfo is None or max_quote_age_seconds <= 0:
        raise MarketFeatureError("timezone-aware as_of and positive quote age limit required")
    if quote.secid != secid or quote.last is None or quote.observed_at is None:
        raise MarketFeatureError("share quote is missing, mismatched or untimestamped")
    if benchmark_quote.last is None or benchmark_quote.observed_at is None:
        raise MarketFeatureError("benchmark quote is missing or untimestamped")
    for item in (quote, benchmark_quote):
        age = (as_of - item.observed_at).total_seconds()
        if age < 0 or age > max_quote_age_seconds:
            raise MarketFeatureError("share or benchmark quote is stale or future-dated")
    if quote.spread_pct is None:
        raise MarketFeatureError("share quote has no valid bid/offer spread")

    def by_session(items: Sequence[MoexDailyCandle]) -> dict[str, MoexDailyCandle]:
        result: dict[str, MoexDailyCandle] = {}
        for candle in items:
            if candle.begin.tzinfo is None or candle.end.tzinfo is None:
                raise MarketFeatureError("candle timestamps must be timezone-aware")
            if candle.end > as_of:
                raise MarketFeatureError("future candle is not eligible")
            session = candle.begin.date().isoformat()
            if session in result and result[session] != candle:
                raise MarketFeatureError("duplicate conflicting session candle")
            result[session] = candle
        return result

    share_by_day, benchmark_by_day = by_session(candles), by_session(benchmark_candles)
    common_days = sorted(set(share_by_day) & set(benchmark_by_day))
    if len(common_days) < 21:
        raise MarketFeatureError("at least 21 aligned daily sessions are required")
    days = common_days[-21:]
    share = [share_by_day[day] for day in days]
    benchmark = [benchmark_by_day[day] for day in days]
    if any(not value.is_finite() for candle in share + benchmark
           for value in (candle.open, candle.high, candle.low, candle.close, candle.volume)):
        raise MarketFeatureError("non-finite candle values")
    if any(c.close <= 0 or c.high <= 0 or c.volume < 0 for c in share + benchmark):
        raise MarketFeatureError("invalid candle values")
    avg_volume = sum((c.volume for c in share[:-1]), Decimal("0")) / Decimal("20")
    if avg_volume <= 0:
        raise MarketFeatureError("20-session average volume is unavailable")

    return_5d = (quote.last / share[-6].close - Decimal("1")) * Decimal("100")
    return_20d = (quote.last / share[0].close - Decimal("1")) * Decimal("100")
    benchmark_return_20d = (
        benchmark_quote.last / benchmark[0].close - Decimal("1")
    ) * Decimal("100")
    volume_ratio = share[-1].volume / avg_volume
    quote_age = int((as_of - quote.observed_at).total_seconds())

    return DownsideSnapshot(
        secid=secid,
        observed_at=quote.observed_at,
        price=quote.last,
        peak_20d=max(c.high for c in share[1:]),
        return_5d_pct=return_5d,
        return_20d_pct=return_20d,
        benchmark_return_20d_pct=benchmark_return_20d,
        volume_ratio_20d=volume_ratio,
        spread_pct=quote.spread_pct,
        quote_age_seconds=quote_age,
        negative_fundamental_evidence=False,
        negative_news_catalyst=False,
    )
