from __future__ import annotations

import math
from collections import defaultdict
from typing import Any


def _clean(bars: list[dict[str, Any]]) -> list[dict[str, float]]:
    result = []
    for bar in bars or []:
        try:
            # Finam candles may encode numeric fields as {"value": ...}.
            # Normalize that representation just like technical_confirmation
            # does, while continuing to accept plain numeric OHLC values.
            item = {}
            for key in ("open", "high", "low", "close"):
                raw_value = bar[key]
                if isinstance(raw_value, dict):
                    raw_value = raw_value.get("value")
                item[key] = float(raw_value)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(v) and v > 0 for v in item.values()):
            continue
        if item["low"] > min(item["open"], item["close"]) or item["high"] < max(item["open"], item["close"]) or item["low"] > item["high"]:
            continue
        result.append(item)
    return result


def _atr(bars: list[dict[str, float]], end: int, period: int = 14) -> float:
    ranges = []
    for i in range(max(0, end - period + 1), end + 1):
        bar = bars[i]
        value = bar["high"] - bar["low"]
        if i:
            prev = bars[i - 1]["close"]
            value = max(value, abs(bar["high"] - prev), abs(bar["low"] - prev))
        ranges.append(value)
    return sum(ranges) / len(ranges) if ranges else 0.0


def _replay(bars, start, entry, stop, side, horizon):
    sign = 1.0 if side == "LONG" else -1.0
    risk = sign * (entry - stop)
    if risk <= 0:
        return None
    target = entry + sign * 2.0 * risk
    future = bars[start:start + horizon]
    for bar in future:
        stop_hit = bar["low"] <= stop if side == "LONG" else bar["high"] >= stop
        target_hit = bar["high"] >= target if side == "LONG" else bar["low"] <= target
        if stop_hit:
            fill = min(bar["open"], stop) if side == "LONG" else max(bar["open"], stop)
            return ((fill - entry) * sign / risk, "stop")
        if target_hit:
            fill = max(bar["open"], target) if side == "LONG" else min(bar["open"], target)
            return ((fill - entry) * sign / risk, "target_2r")
    return ((future[-1]["close"] - entry) * sign / risk, "horizon_close")


def research_trade_plan_methods(
    h1_bars: list[dict[str, Any]], direction: str, *,
    lookahead_bars: int = 12, entry_window_bars: int = 3,
    min_history: int = 30,
) -> dict[str, Any]:
    """Shadow-only walk-forward comparison; never creates an execution plan.

    Each historical decision uses only candles available at that point.
    Entries: close, 0.25-ATR pullback, 0.10-ATR breakout.
    Stops: recent structure, 1.5 ATR, or the tighter of those distances.
    Same-candle stop/target conflicts are resolved conservatively as a stop.
    """
    side = str(direction or "").upper()
    if side not in {"LONG", "SHORT"}:
        return {"available": False, "reason": "invalid direction"}
    bars = _clean(h1_bars)
    minimum = min_history + lookahead_bars + entry_window_bars
    if len(bars) < minimum:
        return {"available": False, "reason": "insufficient H1 history",
                "valid_bars": len(bars), "minimum_required": minimum}

    sign = 1.0 if side == "LONG" else -1.0
    stats = defaultdict(lambda: {"trades": 0, "unfilled": 0, "stops": 0,
                                  "targets": 0, "timeouts": 0, "sum_r": 0.0,
                                  "wins": 0})
    samples = 0
    for i in range(min_history - 1, len(bars) - lookahead_bars - entry_window_bars):
        atr = _atr(bars, i)
        if atr <= 0:
            continue
        close = bars[i]["close"]
        swing = bars[max(0, i - 11):i + 1]
        structural_stop = (min(b["low"] for b in swing) - .2 * atr if side == "LONG"
                           else max(b["high"] for b in swing) + .2 * atr)
        structural_risk = sign * (close - structural_stop)
        if structural_risk <= 0:
            continue
        stop_distances = {"structural": structural_risk, "atr_1_5": 1.5 * atr,
                          "combined": min(structural_risk, 1.5 * atr)}
        entries = {"close": (close, "now"),
                   "pullback_0_25_atr": (close - sign * .25 * atr, "limit"),
                   "breakout_0_10_atr": (close + sign * .10 * atr, "stop")}
        samples += 1
        for entry_name, (entry, entry_type) in entries.items():
            fill_index = i + 1
            if entry_type != "now":
                fill_index = None
                for j in range(i + 1, i + 1 + entry_window_bars):
                    bar = bars[j]
                    if entry_type == "limit":
                        touched = bar["low"] <= entry if side == "LONG" else bar["high"] >= entry
                    else:
                        touched = bar["high"] >= entry if side == "LONG" else bar["low"] <= entry
                    if touched:
                        fill_index = j
                        break
                if fill_index is None:
                    for stop_name in stop_distances:
                        stats[f"{entry_name}|{stop_name}"]["unfilled"] += 1
                    continue
            for stop_name, distance in stop_distances.items():
                key = f"{entry_name}|{stop_name}"
                outcome = _replay(bars, fill_index, entry, entry - sign * distance,
                                  side, lookahead_bars)
                if outcome is None:
                    continue
                value, reason = outcome
                item = stats[key]
                item["trades"] += 1
                item["sum_r"] += value
                item["wins"] += int(value > 0)
                item["stops"] += int(reason == "stop")
                item["targets"] += int(reason == "target_2r")
                item["timeouts"] += int(reason == "horizon_close")

    methods = {}
    for key, item in sorted(stats.items()):
        n = item["trades"]
        methods[key] = {
            "trades": n, "unfilled": item["unfilled"],
            "stop_exits": item["stops"], "target_2r_exits": item["targets"],
            "horizon_closes": item["timeouts"],
            "win_rate_pct": round(100 * item["wins"] / n, 2) if n else None,
            "average_r": round(item["sum_r"] / n, 4) if n else None,
            "total_r": round(item["sum_r"], 4),
        }
    return {
        "available": bool(methods), "mode": "shadow_walk_forward_h1",
        "direction": side, "valid_h1_bars": len(bars),
        "historical_samples": samples, "lookahead_bars": lookahead_bars,
        "entry_window_bars": entry_window_bars, "target": "2R",
        "same_candle_policy": "stop_first_conservative", "methods": methods,
        "warning": "Research only; excludes fees, spread, slippage and market impact. Not an execution plan or evidence of future performance.",
    }
