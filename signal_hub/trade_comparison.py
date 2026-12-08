from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from typing import Any

from .technical_confirmation import _clean_closed_bars
from .trade_management import evaluate_hourly_management


def _r_value(direction: str, entry: float, stop: float, price: float) -> float:
    risk = entry - stop if direction == "LONG" else stop - entry
    move = price - entry if direction == "LONG" else entry - price
    return move / risk


def _stop_fill(bar: dict[str, Any], direction: str, stop: float) -> float:
    opening = float(bar["open"])
    if direction == "LONG":
        return min(opening, stop) if opening <= stop else stop
    return max(opening, stop) if opening >= stop else stop


def _target_fill(bar: dict[str, Any], direction: str, target: float) -> float:
    opening = float(bar["open"])
    if direction == "LONG":
        return max(opening, target) if opening >= target else target
    return min(opening, target) if opening <= target else target


def simulate_exit_comparison(
    plan: dict[str, Any],
    h1_bars: list[dict[str, Any]],
    opened_at: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Replay fixed 1.5R/2R and adaptive exits on identical closed H1 candles.

    Stop is conservatively prioritized when a candle touches both stop and
    target. Gaps are filled at the candle open when that is worse than the
    level. Adaptive stop/target changes take effect only after that candle
    closes. This is a research shadow model, not an execution simulator.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    try:
        direction = str(plan["direction"]).upper()
        entry = float(plan["entry"])
        initial_stop = float(plan["stop"])
        targets = [float(value) for value in plan["targets"]]
        opened = datetime.fromisoformat(str(opened_at).replace("Z", "+00:00"))
        if opened.tzinfo is None:
            opened = opened.replace(tzinfo=timezone.utc)
        if direction not in {"LONG", "SHORT"} or not targets:
            raise ValueError("invalid direction or target list")
        if not all(math.isfinite(v) and v > 0 for v in [entry, initial_stop, *targets]):
            raise ValueError("invalid trade levels")
        risk = entry - initial_stop if direction == "LONG" else initial_stop - entry
        if risk <= 0:
            raise ValueError("initial stop is on the wrong side of entry")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        return {"available": False, "reason": f"invalid comparison plan: {exc}"}

    bars, quality = _clean_closed_bars(h1_bars or [], timeframe="H1", now=current)
    opened = opened.astimezone(timezone.utc)
    # Exclude the candle that was already in progress at the virtual entry time.
    bars = [bar for bar in bars if bar["timestamp"] >= opened.replace(minute=0, second=0, microsecond=0)
            and bar["timestamp"] >= opened]
    if len(bars) < 1:
        return {"available": False, "reason": "no fully post-entry closed H1 candles",
                "data_quality": quality}

    sign = 1.0 if direction == "LONG" else -1.0
    baseline_t1 = entry + sign * 1.5 * risk
    baseline_t2 = entry + sign * 2.0 * risk

    baseline_status = "open"
    baseline_exit_at = None
    baseline_exit_price = None
    baseline_exit_reason = None
    baseline_tp1_hit = False
    baseline_realized_r = 0.0
    baseline_remaining = 1.0

    adaptive_status = "open"
    adaptive_exit_at = None
    adaptive_exit_price = None
    adaptive_exit_reason = None
    adaptive_stop = initial_stop
    adaptive_target = float(targets[-1])

    used = 0
    for bar in bars:
        used += 1
        stamp = bar["timestamp"]
        opening, high, low, close = (
            float(bar["open"]), float(bar["high"]),
            float(bar["low"]), float(bar["close"]),
        )

        # Fixed baseline: original stop, 50% at 1.5R, remaining 50% at 2R.
        if baseline_status == "open":
            stop_hit = low <= initial_stop if direction == "LONG" else high >= initial_stop
            t1_hit = high >= baseline_t1 if direction == "LONG" else low <= baseline_t1
            t2_hit = high >= baseline_t2 if direction == "LONG" else low <= baseline_t2
            if stop_hit:
                fill = _stop_fill(bar, direction, initial_stop)
                baseline_realized_r += baseline_remaining * _r_value(
                    direction, entry, initial_stop, fill
                )
                baseline_remaining = 0.0
                baseline_status = "closed"
                baseline_exit_at, baseline_exit_price = stamp.isoformat(), fill
                baseline_exit_reason = "stop_loss"
            else:
                if t1_hit and not baseline_tp1_hit:
                    fill1 = _target_fill(bar, direction, baseline_t1)
                    baseline_realized_r += 0.5 * _r_value(
                        direction, entry, initial_stop, fill1
                    )
                    baseline_remaining = 0.5
                    baseline_tp1_hit = True
                if t2_hit:
                    fill2 = _target_fill(bar, direction, baseline_t2)
                    baseline_realized_r += baseline_remaining * _r_value(
                        direction, entry, initial_stop, fill2
                    )
                    baseline_remaining = 0.0
                    baseline_status = "closed"
                    baseline_exit_at, baseline_exit_price = stamp.isoformat(), fill2
                    baseline_exit_reason = "fixed_2R_target"

        # Adaptive path: existing stop/target are tested first. Any new level
        # returned by the closed candle becomes active on the next candle.
        if adaptive_status == "open":
            stop_hit = low <= adaptive_stop if direction == "LONG" else high >= adaptive_stop
            # Adaptive target changes are confirmed by the H1 close, not a wick.\n            target_hit = close >= adaptive_target if direction == "LONG" else close <= adaptive_target
            if stop_hit:
                fill = _stop_fill(bar, direction, adaptive_stop)
                adaptive_status = "closed"
                adaptive_exit_at, adaptive_exit_price = stamp.isoformat(), fill
                adaptive_exit_reason = "adaptive_trailing_stop" if adaptive_stop != initial_stop else "initial_stop"
            elif target_hit:
                prefix = [item for item in bars if item["timestamp"] <= stamp]
                evaluation_time = stamp + timedelta(hours=1)
                evaluation_plan = {
                    "available": True, "direction": direction, "entry": entry,
                    "initial_stop": initial_stop, "current_stop": adaptive_stop,
                    "targets": [*targets[:-1], adaptive_target],
                }
                decision = evaluate_hourly_management(
                    evaluation_plan, prefix, now=evaluation_time,
                )
                if decision.get("available") and decision.get("action") == "EXTEND_TARGET":
                    proposed = float(decision.get("target") or adaptive_target)
                    adaptive_target = (
                        max(adaptive_target, proposed) if direction == "LONG"
                        else min(adaptive_target, proposed)
                    )
                    adaptive_stop = (
                        max(adaptive_stop, float(decision.get("proposed_stop") or adaptive_stop))
                        if direction == "LONG"
                        else min(adaptive_stop, float(decision.get("proposed_stop") or adaptive_stop))
                    )
                else:
                    fill = _target_fill(bar, direction, adaptive_target)
                    adaptive_status = "closed"
                    adaptive_exit_at, adaptive_exit_price = stamp.isoformat(), fill
                    adaptive_exit_reason = "adaptive_structure_target"
            elif used >= 20:
                prefix = [item for item in bars if item["timestamp"] <= stamp]
                decision = evaluate_hourly_management(
                    {
                        "available": True, "direction": direction, "entry": entry,
                        "initial_stop": initial_stop, "current_stop": adaptive_stop,
                        "targets": [*targets[:-1], adaptive_target],
                    },
                    prefix, now=stamp + timedelta(hours=1),
                )
                if decision.get("available"):
                    if decision.get("action") == "TIGHTEN_STOP":
                        proposed = float(decision.get("proposed_stop") or adaptive_stop)
                        adaptive_stop = (
                            max(adaptive_stop, proposed) if direction == "LONG"
                            else min(adaptive_stop, proposed)
                        )
                    elif decision.get("action") == "EXTEND_TARGET":
                        proposed = float(decision.get("target") or adaptive_target)
                        adaptive_target = (
                            max(adaptive_target, proposed) if direction == "LONG"
                            else min(adaptive_target, proposed)
                        )

    last = bars[-1]
    baseline_mark_r = baseline_realized_r
    if baseline_status == "open":
        baseline_mark_r += baseline_remaining * _r_value(
            direction, entry, initial_stop, float(last["close"])
        )
    adaptive_mark_r = (
        _r_value(direction, entry, initial_stop, float(last["close"]))
        if adaptive_status == "open" else _r_value(
            direction, entry, initial_stop, float(adaptive_exit_price)
        )
    )
    return {
        "available": True,
        "mode": "closed_h1_shadow_replay",
        "bars_used": used,
        "last_closed_h1_at": last["timestamp"].isoformat(),
        "baseline": {
            "method": "fixed_stop_50pct_at_1.5R_50pct_at_2R",
            "status": baseline_status,
            "realized_or_mark_r": round(baseline_mark_r, 4),
            "exit_at": baseline_exit_at,
            "exit_price": baseline_exit_price,
            "exit_reason": baseline_exit_reason,
            "tp1_hit": baseline_tp1_hit,
        },
        "adaptive": {
            "method": "H1_structure_trailing_stop_and_extendable_target",
            "status": adaptive_status,
            "realized_or_mark_r": round(adaptive_mark_r, 4),
            "exit_at": adaptive_exit_at,
            "exit_price": adaptive_exit_price,
            "exit_reason": adaptive_exit_reason,
            "current_stop": round(adaptive_stop, 8),
            "current_target": round(adaptive_target, 8),
        },
        "difference_r": round(adaptive_mark_r - baseline_mark_r, 4),
        "data_quality": quality,
        "assumptions": [
            "same closed H1 candles for both methods",
            "stop takes priority on same-candle stop/target conflict",
            "gap fills use candle open when worse than level",
            "adaptive changes apply only after candle close",
            "no fees, slippage beyond gap handling, or real order execution",
        ],
    }
