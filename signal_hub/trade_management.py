from __future__ import annotations

import math
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any

from .technical_confirmation import _clean_closed_bars


def evaluate_hourly_management(
    plan: dict[str, Any],
    h1_bars: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    max_bar_age: timedelta = timedelta(hours=3),
) -> dict[str, Any]:
    """Evaluate an existing paper-trade plan using closed H1 candles only.

    This is a decision snapshot, not an order or a guaranteed intrabar stop fill.
    The original entry and initial stop are immutable. A proposed trailing stop
    may only move in the direction that reduces risk.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)

    if not isinstance(plan, dict) or not plan.get("available", True):
        return {"available": False, "action": "NO_UPDATE", "reason": "trade plan unavailable"}
    try:
        side = str(plan["direction"]).upper()
        entry = float(plan["entry"])
        initial_stop = float(plan["initial_stop"])
        current_stop = float(plan.get("current_stop", initial_stop))
        targets = [float(value) for value in plan["targets"]]
        if side not in {"LONG", "SHORT"} or not targets:
            raise ValueError("invalid direction or targets")
        values = [entry, initial_stop, current_stop, *targets]
        if not all(math.isfinite(value) and value > 0 for value in values):
            raise ValueError("non-positive or non-finite plan level")
        risk = entry - initial_stop if side == "LONG" else initial_stop - entry
        if risk <= 0:
            raise ValueError("initial stop is on the wrong side of entry")
        if (side == "LONG" and current_stop < initial_stop) or (
            side == "SHORT" and current_stop > initial_stop
        ):
            raise ValueError("current stop would increase risk")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        return {"available": False, "action": "NO_UPDATE", "reason": f"invalid trade plan: {exc}"}

    bars, quality = _clean_closed_bars(h1_bars or [], timeframe="H1", now=current)
    if len(bars) < 20:
        return {
            "available": False, "action": "NO_UPDATE",
            "reason": "insufficient valid closed H1 candles",
            "h1_bars_used": len(bars), "data_quality": quality,
        }
    last_bar = bars[-1]
    age = current - last_bar["timestamp"]
    if age < timedelta(0) or age > max_bar_age:
        return {
            "available": False, "action": "NO_UPDATE",
            "reason": "latest closed H1 candle is stale",
            "last_closed_h1_at": last_bar["timestamp"].isoformat(),
            "data_quality": quality,
        }

    ranges = []
    for index, bar in enumerate(bars):
        true_range = bar["high"] - bar["low"]
        if index:
            previous_close = bars[index - 1]["close"]
            true_range = max(
                true_range,
                abs(bar["high"] - previous_close),
                abs(bar["low"] - previous_close),
            )
        ranges.append(true_range)
    atr = sum(ranges[-14:]) / 14
    if not math.isfinite(atr) or atr <= 0:
        return {"available": False, "action": "NO_UPDATE", "reason": "invalid H1 ATR"}

    close = float(last_bar["close"])
    signed_r = (close - entry) / risk if side == "LONG" else (entry - close) / risk
    stop_breached = close <= current_stop if side == "LONG" else close >= current_stop
    if stop_breached:
        return {
            "available": True, "action": "EXIT_REVIEW",
            "reason": "closed H1 candle crossed the current stop",
            "close": close, "r_multiple": round(signed_r, 4),
            "current_stop": current_stop,
            "last_closed_h1_at": last_bar["timestamp"].isoformat(),
            "data_quality": quality,
        }

    closes = [float(bar["close"]) for bar in bars]
    mean_fast = sum(closes[-9:]) / 9
    mean_slow = sum(closes[-21:]) / 21
    trend_aligned = mean_fast > mean_slow if side == "LONG" else mean_fast < mean_slow
    median_range = statistics.median(ranges[-50:])
    volatility_ratio = atr / median_range if median_range > 0 else 1.0

    # A confirmed 12-bar swing plus an ATR buffer is a candidate trailing stop.
    recent = bars[-12:]
    candidate_stop = (
        min(bar["low"] for bar in recent) - 0.2 * atr
        if side == "LONG"
        else max(bar["high"] for bar in recent) + 0.2 * atr
    )
    tightened = (
        max(current_stop, candidate_stop)
        if side == "LONG"
        else min(current_stop, candidate_stop)
    )
    stop_changed = (
        tightened > current_stop if side == "LONG" else tightened < current_stop
    )
    # Do not place a stop through the latest close; wait for another H1 close.
    stop_is_valid = tightened < close if side == "LONG" else tightened > close
    if not stop_is_valid:
        tightened = current_stop
        stop_changed = False

    final_target = targets[-1]
    target_reached = close >= final_target if side == "LONG" else close <= final_target
    extension = None
    if target_reached and trend_aligned and volatility_ratio >= 1.0:
        extension_levels = []
        sample = bars[-48:]
        for index in range(2, len(sample) - 2):
            bar = sample[index]
            neighbors = sample[index - 2:index] + sample[index + 1:index + 3]
            level = float(bar["high"] if side == "LONG" else bar["low"])
            beyond = level > close if side == "LONG" else level < close
            pivot = (
                all(level >= float(other["high"]) for other in neighbors)
                if side == "LONG"
                else all(level <= float(other["low"]) for other in neighbors)
            )
            if beyond and pivot:
                extension_levels.append(level)
        if extension_levels:
            extension = min(extension_levels) if side == "LONG" else max(extension_levels)

    if extension is not None:
        action = "EXTEND_TARGET"
    elif stop_changed:
        action = "TIGHTEN_STOP"
    else:
        action = "HOLD"

    return {
        "available": True,
        "action": action,
        "reason": (
            "next confirmed H1 structure level found beyond target"
            if extension is not None
            else "closed H1 trend/volatility and structure evaluation"
        ),
        "entry": entry,
        "initial_stop": initial_stop,
        "current_stop": current_stop,
        "proposed_stop": round(tightened, 8),
        "target": round(extension, 8) if extension is not None else final_target,
        "target_extended": extension is not None,
        "target_extension_requires_confirmation": extension is not None,
        "r_multiple": round(signed_r, 4),
        "trend": "aligned" if trend_aligned else "not_aligned",
        "volatility_ratio": round(volatility_ratio, 4),
        "atr_h1_14": round(atr, 8),
        "last_closed_h1_at": last_bar["timestamp"].isoformat(),
        "data_quality": quality,
        "status": "paper_decision_only_no_orders",
    }
