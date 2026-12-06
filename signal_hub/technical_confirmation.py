from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Any

MOSCOW = ZoneInfo("Europe/Moscow")
MIN_BARS = 55


def _decimal_value(value: Any) -> float:
    if isinstance(value, dict):
        value = value.get("value")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("non-finite OHLC value")
    return result


def _timestamp(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _clean_closed_bars(
    raw_bars: list[dict[str, Any]], *, timeframe: str, now: datetime
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    duration = timedelta(hours=1) if timeframe == "H1" else timedelta(days=1)
    current = now.astimezone(timezone.utc)
    unique: dict[datetime, dict[str, Any]] = {}
    rejected = 0
    unfinished = 0
    for raw in raw_bars:
        try:
            stamp = _timestamp(raw["timestamp"])
            if raw.get("is_data_snapshot") is True:
                unfinished += 1
                continue
            if timeframe == "H1":
                if stamp + duration > current:
                    unfinished += 1
                    continue
            elif stamp.astimezone(MOSCOW).date() >= current.astimezone(MOSCOW).date():
                unfinished += 1
                continue
            candle = {
                "timestamp": stamp,
                "open": _decimal_value(raw["open"]),
                "high": _decimal_value(raw["high"]),
                "low": _decimal_value(raw["low"]),
                "close": _decimal_value(raw["close"]),
            }
            if candle["high"] < max(candle["open"], candle["close"], candle["low"]):
                raise ValueError("invalid candle high")
            if candle["low"] > min(candle["open"], candle["close"], candle["high"]):
                raise ValueError("invalid candle low")
            if candle["high"] < candle["low"]:
                raise ValueError("high below low")
            unique[stamp] = candle
        except (KeyError, TypeError, ValueError, OverflowError):
            rejected += 1
    bars = [unique[key] for key in sorted(unique)]
    return bars, {"invalid_or_unparseable": rejected, "unfinished_or_snapshot": unfinished}


def _ema(values: list[float], period: int) -> list[float]:
    alpha = 2.0 / (period + 1)
    result = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (1.0 - alpha) * result[-1])
    return result


def analyze_technical_confirmation(
    h1_bars: list[dict[str, Any]],
    daily_bars: list[dict[str, Any]],
    direction: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Confirm signal direction with closed Finam H1 bars and D1 trend.

    H1: last close must be on the correct side of EMA20 and EMA20 rising/falling.
    D1: last close must be on the correct side of EMA20, with EMA20 above/below EMA50.
    Insufficient or poor-quality data never earns points.
    """
    direction = str(direction or "").upper()
    if direction not in {"LONG", "SHORT"}:
        return {
            "h1_confirmed": False, "trend_confirmed": False,
            "reasons": ["invalid signal direction"],
        }
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)

    h1, h1_quality = _clean_closed_bars(h1_bars, timeframe="H1", now=current)
    daily, daily_quality = _clean_closed_bars(daily_bars, timeframe="D1", now=current)
    result: dict[str, Any] = {
        "h1_confirmed": False,
        "trend_confirmed": False,
        "h1_bars_used": len(h1),
        "daily_bars_used": len(daily),
        "h1_data_quality": h1_quality,
        "daily_data_quality": daily_quality,
        "reasons": [],
    }

    if len(h1) >= MIN_BARS:
        closes = [bar["close"] for bar in h1]
        ema20 = _ema(closes, 20)
        if direction == "LONG":
            confirmed = closes[-1] > ema20[-1] and ema20[-1] > ema20[-2]
        else:
            confirmed = closes[-1] < ema20[-1] and ema20[-1] < ema20[-2]
        result["h1_confirmed"] = confirmed
        result["reasons"].append(
            "H1 close/EMA20 and EMA20 slope confirm direction"
            if confirmed else "H1 does not confirm signal direction"
        )
    else:
        result["reasons"].append(
            f"H1 confirmation unavailable: need at least {MIN_BARS} closed valid bars"
        )

    if len(daily) >= MIN_BARS:
        closes = [bar["close"] for bar in daily]
        ema20 = _ema(closes, 20)
        ema50 = _ema(closes, 50)
        if direction == "LONG":
            confirmed = closes[-1] > ema20[-1] and ema20[-1] > ema50[-1]
        else:
            confirmed = closes[-1] < ema20[-1] and ema20[-1] < ema50[-1]
        result["trend_confirmed"] = confirmed
        result["reasons"].append(
            "D1 close/EMA20/EMA50 confirm trend direction"
            if confirmed else "D1 trend does not confirm signal direction"
        )
    else:
        result["reasons"].append(
            f"D1 trend unavailable: need at least {MIN_BARS} closed valid bars"
        )
    return result

def calculate_atr_targets(
    h1_bars: list[dict[str, Any]],
    direction: str,
    reference_price: float,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build transparent 1.5-ATR / 2.5-ATR planning targets from closed H1 bars.

    These are system estimates, not provider targets or guaranteed execution prices.
    At least 20 clean, closed H1 candles are required; missing/poor data fails closed.
    """
    direction = str(direction or "").upper()
    try:
        reference = float(reference_price)
    except (TypeError, ValueError):
        reference = 0.0
    if direction not in {"LONG", "SHORT"} or not math.isfinite(reference) or reference <= 0:
        return {"available": False, "reason": "invalid direction or reference price"}

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    bars, quality = _clean_closed_bars(h1_bars, timeframe="H1", now=current)
    if len(bars) < 20:
        return {
            "available": False,
            "reason": "insufficient closed H1 history",
            "h1_bars_used": len(bars),
            "data_quality": quality,
        }

    true_ranges: list[float] = []
    for index, bar in enumerate(bars):
        intrabar = bar["high"] - bar["low"]
        if index == 0:
            true_ranges.append(intrabar)
            continue
        previous_close = bars[index - 1]["close"]
        true_ranges.append(max(
            intrabar,
            abs(bar["high"] - previous_close),
            abs(bar["low"] - previous_close),
        ))
    atr = sum(true_ranges[-14:]) / 14
    if not math.isfinite(atr) or atr <= 0:
        return {
            "available": False,
            "reason": "ATR could not be calculated from valid H1 bars",
            "h1_bars_used": len(bars),
            "data_quality": quality,
        }

    sign = 1.0 if direction == "LONG" else -1.0
    return {
        "available": True,
        "method": "H1 ATR(14)",
        "h1_bars_used": len(bars),
        "data_quality": quality,
        "atr": round(atr, 8),
        "reference_price": reference,
        "targets": [
            round(reference + sign * 1.5 * atr, 8),
            round(reference + sign * 2.5 * atr, 8),
        ],
    }

