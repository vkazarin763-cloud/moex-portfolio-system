from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from .technical_confirmation import _clean_closed_bars


def build_trade_plan(
    h1_bars: list[dict[str, Any]],
    quote: dict[str, Any],
    direction: str,
    *,
    now: datetime | None = None,
    max_quote_age: timedelta = timedelta(minutes=15),
    max_bar_age: timedelta = timedelta(hours=3),
    max_stop_atr: float = 2.5,
    min_main_rr: float = 2.0,
) -> dict[str, Any]:
    """Build a deterministic, read-only H1 trade plan; fail closed on stale data.

    Entry uses ask for LONG / bid for SHORT when available, otherwise the
    timestamped last quote. Stop uses the recent 12-bar swing plus 0.2 ATR.
    Targets are 1.5R and 2R. These are estimates, not execution instructions.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    side = str(direction or "").upper()
    if side not in {"LONG", "SHORT"}:
        return {"available": False, "reason": "invalid direction"}
    if not isinstance(quote, dict):
        return {"available": False, "reason": "Finam quote unavailable"}

    try:
        quote_time = datetime.fromisoformat(
            str(quote["observed_at"]).replace("Z", "+00:00")
        )
        if quote_time.tzinfo is None:
            quote_time = quote_time.replace(tzinfo=timezone.utc)
        quote_age = current - quote_time.astimezone(timezone.utc)
        if quote_age < timedelta(seconds=-60) or quote_age > max_quote_age:
            return {"available": False, "reason": "Finam quote is stale or future-dated"}
        last = float(quote["price"])
        if not math.isfinite(last) or last <= 0:
            raise ValueError("invalid last price")
        executable_side = "ask" if side == "LONG" else "bid"
        raw_entry = quote.get(executable_side)
        entry = float(raw_entry) if raw_entry is not None else last
        if not math.isfinite(entry) or entry <= 0:
            raise ValueError("invalid bid/ask")
    except (KeyError, TypeError, ValueError, OverflowError):
        return {"available": False, "reason": "Finam quote has invalid price or timestamp"}

    bars, quality = _clean_closed_bars(h1_bars or [], timeframe="H1", now=current)
    if len(bars) < 20:
        return {
            "available": False, "reason": "insufficient valid closed H1 candles",
            "h1_bars_used": len(bars), "data_quality": quality,
        }
    last_bar_age = current - bars[-1]["timestamp"]
    if last_bar_age < timedelta(0) or last_bar_age > max_bar_age:
        return {
            "available": False, "reason": "latest closed H1 candle is stale",
            "h1_bars_used": len(bars), "last_bar_at": bars[-1]["timestamp"].isoformat(),
            "data_quality": quality,
        }

    ranges = []
    for index, bar in enumerate(bars):
        span = bar["high"] - bar["low"]
        if index:
            previous_close = bars[index - 1]["close"]
            span = max(span, abs(bar["high"] - previous_close),
                       abs(bar["low"] - previous_close))
        ranges.append(span)
    atr = sum(ranges[-14:]) / 14
    if not math.isfinite(atr) or atr <= 0:
        return {"available": False, "reason": "H1 ATR(14) is invalid"}

    swing = bars[-12:]
    if side == "LONG":
        stop = min(bar["low"] for bar in swing) - 0.2 * atr
        risk = entry - stop
    else:
        stop = max(bar["high"] for bar in swing) + 0.2 * atr
        risk = stop - entry
    if not math.isfinite(risk) or risk <= 0:
        return {"available": False, "reason": "structure stop is on the wrong side of entry"}
    if risk > max_stop_atr * atr:
        return {
            "available": False, "reason": "structure stop is too wide versus H1 ATR",
            "stop_distance": round(risk, 8), "atr": round(atr, 8),
        }

    sign = 1.0 if side == "LONG" else -1.0
    target1 = entry + sign * 1.5 * risk
    target2 = entry + sign * 2.0 * risk
    rr_main = abs(target2 - entry) / risk
    if rr_main < min_main_rr:
        return {"available": False, "reason": "main target risk/reward is below threshold"}

    return {
        "available": True,
        "method": "Finam quote (ask/bid, fallback last) + H1 swing(12) +/- 0.2 ATR(14); targets 1.5R/2R",
        "source": quote.get("source") or "Finam Trade API",
        "instrument": quote.get("instrument"),
        "quote_at": quote_time.astimezone(timezone.utc).isoformat(),
        "quote_age_seconds": max(0, int(quote_age.total_seconds())),
        "entry_basis": executable_side if quote.get(executable_side) is not None else "last",
        "entry": round(entry, 8),
        "stop": round(stop, 8),
        "targets": [round(target1, 8), round(target2, 8)],
        "risk_per_unit": round(risk, 8),
        "reward_risk": [1.5, round(rr_main, 4)],
        "atr_h1_14": round(atr, 8),
        "h1_bars_used": len(bars),
        "last_closed_h1_at": bars[-1]["timestamp"].isoformat(),
        "data_quality": quality,
        "status": "proposed_levels_not_orders",
    }
