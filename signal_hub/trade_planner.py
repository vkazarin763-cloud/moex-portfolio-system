from __future__ import annotations

import math
import statistics
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Any

from .technical_confirmation import _clean_closed_bars
from .trade_costs import estimate_round_trip_costs

MOSCOW = ZoneInfo("Europe/Moscow")


def _pivot_levels(bars: list[dict[str, Any]], side: str, entry: float) -> list[float]:
    """Return confirmed local H1 swing levels beyond entry, nearest first."""
    sample = bars[-48:]
    levels: list[float] = []
    for index in range(2, len(sample) - 2):
        bar = sample[index]
        if side == "LONG":
            level = float(bar["high"])
            neighbors = sample[index - 2:index] + sample[index + 1:index + 3]
            if level > entry and all(level >= float(other["high"]) for other in neighbors):
                levels.append(level)
        else:
            level = float(bar["low"])
            neighbors = sample[index - 2:index] + sample[index + 1:index + 3]
            if level < entry and all(level <= float(other["low"]) for other in neighbors):
                levels.append(level)
    levels.sort(reverse=(side == "SHORT"))
    return levels


def _dedupe_levels(levels: list[float], tolerance: float) -> list[float]:
    result: list[float] = []
    for level in levels:
        if not result or all(abs(level - existing) > tolerance for existing in result):
            result.append(level)
    return result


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
    Targets adapt to confirmed H1 swing levels, trend alignment and volatility.
    These are estimates, not execution instructions.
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
    local_now = current.astimezone(MOSCOW)
    local_bar = bars[-1]["timestamp"].astimezone(MOSCOW)
    # At the opening of a new MOEX session, the latest valid closed H1 bar
    # can legitimately belong to the previous trading day. Allow it only
    # during the early opening window and for a bounded overnight gap.
    # It remains prior-session context, never current-session confirmation.
    previous_session_grace = (
        last_bar_age >= timedelta(0)
        and last_bar_age <= timedelta(hours=18)
        and local_bar.date() < local_now.date()
        and local_now.hour < 10
    )
    if last_bar_age < timedelta(0) or (
        last_bar_age > max_bar_age and not previous_session_grace
    ):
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
        structural_stop = min(bar["low"] for bar in swing) - 0.2 * atr
        stop = min(structural_stop, entry - 0.8 * atr)
        risk = entry - stop
    else:
        structural_stop = max(bar["high"] for bar in swing) + 0.2 * atr
        stop = max(structural_stop, entry + 0.8 * atr)
        risk = stop - entry
    if not math.isfinite(risk) or risk <= 0:
        return {"available": False, "reason": "structure stop is on the wrong side of entry"}
    if risk > max_stop_atr * atr:
        return {
            "available": False, "reason": "structure stop is too wide versus H1 ATR",
            "stop_distance": round(risk, 8), "atr": round(atr, 8),
        }

    closes = [float(bar["close"]) for bar in bars]
    ema_fast = sum(closes[-9:]) / 9
    ema_slow = sum(closes[-21:]) / 21
    trend_aligned = ema_fast > ema_slow if side == "LONG" else ema_fast < ema_slow
    median_range = statistics.median(ranges[-50:])
    volatility_ratio = atr / median_range if median_range > 0 else 1.0

    # Extend the second objective only when both the H1 trend and volatility
    # support continuation. Otherwise retain a conservative 2R projection.
    projected_main_r = 2.5 if trend_aligned and volatility_ratio >= 1.15 else 2.0
    levels = _dedupe_levels(_pivot_levels(bars, side, entry), tolerance=0.25 * atr)
    sign = 1.0 if side == "LONG" else -1.0
    structural_rr = [abs(level - entry) / risk for level in levels]

    # Build three ordered objectives. Confirmed H1 swing levels take priority;
    # volatility/trend-aware R projections are used only when structure is absent.
    target1_rr = 1.5
    target1 = entry + sign * target1_rr * risk
    target1_method = "adaptive_projection_1.5R"
    for level, rr in zip(levels, structural_rr):
        if rr >= 1.2:
            target1 = level
            target1_rr = rr
            target1_method = "nearest_confirmed_H1_swing"
            break

    target2_rr = max(projected_main_r, target1_rr + 0.5)
    target2 = entry + sign * target2_rr * risk
    target2_method = f"adaptive_projection_{target2_rr:.2f}R"
    for level, rr in zip(levels, structural_rr):
        if rr >= max(min_main_rr, projected_main_r) and rr > target1_rr:
            target2 = level
            target2_rr = rr
            target2_method = "next_confirmed_H1_swing"
            break

    extension_rr = max(3.0, target2_rr + 0.75)
    target3 = entry + sign * extension_rr * risk
    target3_method = f"adaptive_extension_{extension_rr:.2f}R"
    for level, rr in zip(levels, structural_rr):
        if rr >= 3.0 and rr > target2_rr:
            target3 = level
            extension_rr = rr
            target3_method = "next_confirmed_H1_swing_extension"
            break

    targets = [target1, target2, target3]
    reward_risk = [abs(value - entry) / risk for value in targets]
    if (reward_risk[0] <= 0 or reward_risk[1] < min_main_rr
            or reward_risk[0] >= reward_risk[1]
            or reward_risk[1] >= reward_risk[2]):
        return {"available": False, "reason": "adaptive three-target structure failed risk/reward validation"}

    costs = estimate_round_trip_costs(
        str(quote.get("instrument") or ""), side, entry, stop, targets,
        float(quote.get("bid") or entry), float(quote.get("ask") or entry),
    )
    if costs.get("available") is not True:
        return {"available": False, "reason": costs.get("reason", "trade_cost_estimate_unavailable")}
    if not costs["tp1_net_positive"]:
        return {"available": False, "reason": "tp1_does_not_cover_commission_and_spread",
                "cost_analysis": costs}
    if costs.get("tp2_net_reward_risk") is None or costs["tp2_net_reward_risk"] < 1.25:
        return {"available": False, "reason": "tp2_net_reward_risk_below_1_25_after_costs",
                "cost_analysis": costs}

    return {
        "available": True,
        "cost_analysis": costs,
        "method": "Finam quote + H1 swing stop + adaptive H1 structure/trend/volatility targets",
        "target_method": [target1_method, target2_method, target3_method],
        "trend": "aligned" if trend_aligned else "not_aligned",
        "volatility_ratio": round(volatility_ratio, 4),
        "source": quote.get("source") or "Finam Trade API",
        "instrument": quote.get("instrument"),
        "quote_at": quote_time.astimezone(timezone.utc).isoformat(),
        "quote_age_seconds": max(0, int(quote_age.total_seconds())),
        "entry_basis": executable_side if quote.get(executable_side) is not None else "last",
        "entry": round(entry, 8),
        "stop": round(stop, 8),
        "targets": [round(value, 8) for value in targets],
        "risk_per_unit": round(risk, 8),
        "reward_risk": [round(value, 4) for value in reward_risk],
        "atr_h1_14": round(atr, 8),
        "h1_bars_used": len(bars),
        "last_closed_h1_at": bars[-1]["timestamp"].isoformat(),
        "h1_context": "previous_session_only" if previous_session_grace else "recent_closed_candle",
        "h1_current_session_confirmed": not previous_session_grace,
        "data_quality": quality,
        "status": "proposed_levels_not_orders",
    }
