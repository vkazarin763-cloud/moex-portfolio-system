from __future__ import annotations

import math
import os
import time
from statistics import median
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from signal_hub.technical_confirmation import _clean_closed_bars, analyze_technical_confirmation
from signal_hub.trade_costs import estimate_round_trip_costs
from research_agents.filter_outcomes import make_observation_key


def _volume(bar: dict[str, Any]) -> float | None:
    raw = bar.get("volume")
    if isinstance(raw, dict):
        raw = raw.get("value")
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _attach_volumes(clean_bars: list[dict[str, Any]], raw_bars: list[dict[str, Any]]) -> None:
    by_timestamp = {}
    for raw in raw_bars or []:
        try:
            stamp = datetime.fromisoformat(str(raw["timestamp"]).replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            by_timestamp[stamp.astimezone(timezone.utc)] = _volume(raw)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    for bar in clean_bars:
        bar["volume"] = by_timestamp.get(bar["timestamp"])


def _daily_trigger(bars: list[dict[str, Any]]) -> dict[str, Any] | None:
    if len(bars) < 22:
        return None
    prior, latest = bars[-21:-1], bars[-1]
    close = latest["close"]
    high20 = max(item["high"] for item in prior)
    low20 = min(item["low"] for item in prior)
    reference = bars[-6]["close"]
    momentum = close / reference - 1.0 if reference > 0 else 0.0
    volumes = [_volume(item) for item in bars[-21:-1]]
    valid = [value for value in volumes if value is not None and value > 0]
    latest_volume = _volume(latest)
    volume_ratio = (
        latest_volume / (sum(valid) / len(valid))
        if latest_volume is not None and latest_volume > 0 and valid else None
    )
    direction = trigger = None
    if close > high20:
        direction, trigger = "LONG", "D1_20_BAR_BREAKOUT"
    elif close < low20:
        direction, trigger = "SHORT", "D1_20_BAR_BREAKDOWN"
    elif momentum >= 0.03 and volume_ratio is not None and volume_ratio >= 1.8:
        direction, trigger = "LONG", "D1_MOMENTUM_VOLUME"
    elif momentum <= -0.03 and volume_ratio is not None and volume_ratio >= 1.8:
        direction, trigger = "SHORT", "D1_MOMENTUM_VOLUME"
    if not direction:
        return None
    return {
        "direction": direction,
        "trigger": trigger,
        "daily_momentum_pct": round(momentum * 100, 3),
        "volume_ratio_20d": round(volume_ratio, 3) if volume_ratio is not None else None,
        "breakout_reference": round(high20 if direction == "LONG" else low20, 8),
        "daily_close": round(close, 8),
    }


def _atr_value(bars: list[dict[str, Any]], period: int = 14) -> float | None:
    if len(bars) < period + 1:
        return None
    ranges = []
    for index in range(1, len(bars)):
        bar, previous = bars[index], bars[index - 1]
        ranges.append(max(
            bar["high"] - bar["low"],
            abs(bar["high"] - previous["close"]),
            abs(bar["low"] - previous["close"]),
        ))
    value = sum(ranges[-period:]) / period
    return value if math.isfinite(value) and value > 0 else None


def _market_regime(daily: list[dict[str, Any]], direction: str, atr: float) -> dict[str, Any]:
    closes = [float(bar["close"]) for bar in daily]
    if len(closes) < 55 or atr <= 0:
        return {"name": "unknown", "trend_strength_atr": None}
    def ema(values: list[float], period: int) -> float:
        alpha = 2.0 / (period + 1.0)
        value = values[0]
        for item in values[1:]:
            value = alpha * item + (1.0 - alpha) * value
        return value

    ema20 = ema(closes[-60:], 20)
    ema50 = ema(closes[-100:] if len(closes) >= 100 else closes, 50)
    slope = (closes[-1] - closes[-11]) / 10
    normalized_slope = slope / atr
    aligned = (closes[-1] > ema20 > ema50 and slope > 0) if direction == "LONG" else (
        closes[-1] < ema20 < ema50 and slope < 0
    )
    if aligned and abs(normalized_slope) >= 0.12:
        name = "strong_trend" if abs(normalized_slope) >= 0.35 else "trend"
    elif abs(normalized_slope) < 0.12 and abs(closes[-1] - ema20) <= atr:
        name = "range"
    else:
        name = "transition"
    return {
        "name": name,
        "trend_strength_atr": round(abs(normalized_slope), 4),
        "ema20": round(ema20, 8),
        "ema50": round(ema50, 8),
        "direction_aligned": aligned,
    }


def _structural_targets(daily: list[dict[str, Any]], entry: float, direction: str,
                        daily_atr: float, regime: str, risk: float) -> tuple[list[float], str]:
    # Use confirmed local D1 swing levels first; volatility projections extend
    # the ladder only when the chart does not contain enough structural levels.
    window = daily[-80:]
    levels = []
    for index in range(2, len(window) - 2):
        bar = window[index]
        if direction == "LONG":
            pivot = bar["high"] >= max(x["high"] for x in window[index-2:index+3])
            level = float(bar["high"])
            valid = pivot and level > entry
        else:
            pivot = bar["low"] <= min(x["low"] for x in window[index-2:index+3])
            level = float(bar["low"])
            valid = pivot and 0 < level < entry
        if valid and all(abs(level - old) / max(entry, 1e-12) > 0.001 for old in levels):
            levels.append(level)
    levels = sorted(levels, reverse=(direction == "SHORT"))
    # Ignore nearby levels that do not offer at least 1.2 times the initial risk.
    sign = 1.0 if direction == "LONG" else -1.0
    targets = [x for x in levels if (x - entry) * sign >= 1.2 * risk][:3]
    factors = {
        "strong_trend": (1.5, 3.0, 6.0),
        "trend": (1.2, 2.4, 4.5),
        "range": (0.7, 1.2, 2.0),
        "transition": (1.0, 2.0, 3.5),
        "unknown": (1.0, 2.0, 3.0),
    }.get(regime, (1.0, 2.0, 3.0))
    projections = [entry + sign * max(daily_atr * factor, risk * 1.2) for factor in factors]
    for projected in projections:
        if len(targets) >= 3:
            break
        if projected <= 0:
            continue
        if all((projected - old) * sign > 0 for old in targets) and (
            not targets or (projected - targets[-1]) * sign > 0
        ):
            targets.append(projected)
    targets = sorted(targets, reverse=(direction == "SHORT"))[:3]
    return targets, "daily_swing_levels_then_regime_volatility_projection"


def _trade_plan_from_quote(raw_h1, quote, direction, *, now, raw_d1=None, trigger=None, instrument=None):
    """Build a market-regime-aware shadow plan from fresh Finam quotes and closed candles."""
    try:
        observed = datetime.fromisoformat(str(quote["observed_at"]).replace("Z", "+00:00"))
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        age = now - observed.astimezone(timezone.utc)
        if age < timedelta(minutes=-2) or age > timedelta(minutes=15):
            return {"available": False, "reason": "stale_or_future_quote", "quote_age_seconds": round(age.total_seconds(), 1)}
        bid, ask = float(quote["bid"]), float(quote["ask"])
        if not (math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask):
            return {"available": False, "reason": "invalid_two_sided_quote"}
        entry = ask if direction == "LONG" else bid
        spread_pct = ((ask - bid) / ((ask + bid) / 2)) * 100
    except (KeyError, TypeError, ValueError, OverflowError):
        return {"available": False, "reason": "quote_missing_bid_ask_or_timestamp"}

    h1, quality = _clean_closed_bars(raw_h1, timeframe="H1", now=now)
    if len(h1) < 55:
        return {"available": False, "reason": "insufficient_closed_h1_history", "h1_bars_used": len(h1), "data_quality": quality}
    atr_h1 = _atr_value(h1)
    if atr_h1 is None:
        return {"available": False, "reason": "invalid_h1_atr", "data_quality": quality}

    daily, daily_quality = _clean_closed_bars(raw_d1 or [], timeframe="D1", now=now)
    if len(daily) < 55:
        return {"available": False, "reason": "insufficient_closed_d1_history_for_regime", "d1_bars_used": len(daily), "data_quality": {"h1": quality, "d1": daily_quality}}
    atr_d1 = _atr_value(daily)
    if atr_d1 is None:
        return {"available": False, "reason": "invalid_d1_atr", "data_quality": {"h1": quality, "d1": daily_quality}}

    regime = _market_regime(daily, direction, atr_d1)
    recent = h1[-12:]
    sign = 1.0 if direction == "LONG" else -1.0
    if direction == "LONG":
        structural_stop = min(float(bar["low"]) for bar in recent) - 0.2 * atr_h1
        stop = min(structural_stop, entry - 0.8 * atr_h1)
    else:
        structural_stop = max(float(bar["high"]) for bar in recent) + 0.2 * atr_h1
        stop = max(structural_stop, entry + 0.8 * atr_h1)
    risk = abs(entry - stop)
    if not math.isfinite(risk) or risk <= 0 or risk > 4.0 * atr_h1:
        return {"available": False, "reason": "structural_stop_risk_too_wide_or_invalid",
                "risk_distance": round(risk, 8), "atr_h1": round(atr_h1, 8),
                "data_quality": {"h1": quality, "d1": daily_quality}}

    targets, target_method = _structural_targets(
        daily, entry, direction, atr_d1, regime["name"], risk
    )
    if len(targets) != 3 or any(not math.isfinite(x) or x <= 0 for x in targets):
        return {"available": False, "reason": "unable_to_build_three_positive_market_based_targets",
                "data_quality": {"h1": quality, "d1": daily_quality}}
    rewards = [abs(target - entry) / risk for target in targets]
    target_pcts = [abs(target / entry - 1.0) * 100 for target in targets]
    if any(rewards[i] >= rewards[i+1] for i in range(2)):
        return {"available": False, "reason": "non_monotonic_adaptive_targets"}

    costs = estimate_round_trip_costs(
        str(instrument or quote.get("instrument") or ""), direction, entry, stop,
        targets, bid, ask,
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
        "method": "market_regime + H1 swing-structure stop + D1 swing/ATR targets",
        "market_regime": regime,
        "trigger": trigger,
        "entry": round(entry, 8),
        "stop": round(stop, 8),
        "targets": [round(target, 8) for target in targets],
        "target_distance_pct": [round(x, 4) for x in target_pcts],
        "reward_risk": [round(x, 3) for x in rewards],
        "risk_distance": round(risk, 8),
        "risk_distance_pct": round(risk / entry * 100, 4),
        "atr_h1_14": round(atr_h1, 8),
        "atr_d1_14": round(atr_d1, 8),
        "target_method": target_method,
        "stop_method": "12_closed_H1_swing_extreme_plus_0.2_ATR_buffer_minimum_0.8_ATR",
        "quote_at": observed.isoformat(),
        "quote_age_seconds": round(age.total_seconds(), 1),
        "quote_last": quote.get("price"),
        "bid": bid,
        "ask": ask,
        "spread_pct": round(spread_pct, 5),
        "last_closed_h1_at": h1[-1]["timestamp"].isoformat(),
        "last_closed_d1_at": daily[-1]["timestamp"].isoformat(),
        "h1_bars_used": len(h1),
        "d1_bars_used": len(daily),
        "data_quality": {"h1": quality, "d1": daily_quality},
        "approval": "not_ai_reviewed",
        "execution": "virtual_shadow_only",
    }

def _filter_observation(instrument, trigger, h1, current, *, rejected_at, rejection_reason,
                        trade_plan=None, liquidity_metrics=None):
    item = {
        **instrument, **trigger,
        "observation_at": current.isoformat(),
        "observed_h1_at": h1[-1]["timestamp"].isoformat(),
        "reference_price": round(float(h1[-1]["close"]), 8),
        "reference_source": "last_closed_h1_close",
        "rejected_at": rejected_at,
        "rejection_reason": rejection_reason,
        "trade_plan": trade_plan or {},
        "liquidity_metrics": liquidity_metrics or {},
    }
    item["observation_key"] = make_observation_key(item)
    return item


def technical_reason(plan, active_h1_bars, median_h1_volume, spread_pct,
                     max_spread_pct, min_active_h1_bars):
    if plan.get("available") is not True:
        return plan.get("reason", "trade_plan_unavailable")
    if spread_pct is None or spread_pct > max_spread_pct:
        return "spread_missing_or_above_threshold"
    if active_h1_bars < min_active_h1_bars:
        return "insufficient_active_h1_bars"
    if median_h1_volume is None or median_h1_volume <= 0:
        return "median_h1_volume_missing_or_zero"
    return "liquidity_gate_failed_unspecified"


def scan_history(client, instruments: list[dict[str, Any]], *,
                 now: datetime | None = None, budget_seconds: int = 900,
                 request_spacing_seconds: float = 0.32,
                 min_volume_ratio: float = 0.20,
                 blocked_instruments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Read-only broad-market H1/D1 discovery; no plans, persistence or orders."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    started, deadline = time.monotonic(), time.monotonic() + max(1, budget_seconds)
    candidates, errors, filter_observations = [], [], []
    stoplist_observations, recovered_symbols = [], []
    blocked_symbols = {item.get("symbol") for item in (blocked_instruments or [])}
    stale = history_ok = scanned = low_activity = slots_consumed = 0
    stage_counts = {
        "scanned": 0, "d1_history_requested": 0, "d1_history_valid": 0,
        "h1_history_requested": 0, "h1_history_valid": 0,
        "insufficient_history": 0, "stale_history": 0,
        "fresh_history": 0, "no_d1_trigger": 0, "d1_trigger_found": 0,
        "h1_or_d1_confirmation_failed": 0, "low_activity_failed": 0,
        "quote_requested": 0, "quote_or_plan_unavailable": 0,
        "liquidity_failed": 0, "liquidity_passed": 0,
        "scan_errors": 0, "stoplist_skipped": 0,
    }
    request_timings = {"d1_seconds": 0.0, "h1_seconds": 0.0, "quote_seconds": 0.0}
    h1_start, d1_start = current - timedelta(days=30), current - timedelta(days=120)
    last_request_at = 0.0

    def fetch(symbol: str, timeframe: str, start: datetime) -> list[dict[str, Any]]:
        nonlocal last_request_at
        wait = request_spacing_seconds - (time.monotonic() - last_request_at)
        if last_request_at and wait > 0:
            time.sleep(wait)
        for attempt in range(4):
            try:
                result = client.historical_bars(symbol, timeframe, start, current)
                last_request_at = time.monotonic()
                return result
            except requests.HTTPError as exc:
                response = getattr(exc, "response", None)
                status_code = getattr(response, "status_code", None)
                if status_code != 429 or attempt >= 3:
                    raise
                retry_after = getattr(response, "headers", {}).get("Retry-After")
                try:
                    delay = max(1.0, float(retry_after))
                except (TypeError, ValueError):
                    delay = float(2 ** (attempt + 1))
                time.sleep(min(delay, 12.0))
        raise RuntimeError("Finam retry loop exhausted")

    def fetch_quote(symbol: str) -> dict[str, Any]:
        nonlocal last_request_at
        wait = request_spacing_seconds - (time.monotonic() - last_request_at)
        if last_request_at and wait > 0:
            time.sleep(wait)
        for attempt in range(4):
            try:
                result = client.latest_quote(symbol)
                last_request_at = time.monotonic()
                return result
            except requests.HTTPError as exc:
                response = getattr(exc, "response", None)
                if getattr(response, "status_code", None) != 429 or attempt >= 3:
                    raise
                retry_after = getattr(response, "headers", {}).get("Retry-After")
                try:
                    delay = max(1.0, float(retry_after))
                except (TypeError, ValueError):
                    delay = float(2 ** (attempt + 1))
                time.sleep(min(delay, 12.0))
        raise RuntimeError("Finam quote retry loop exhausted")

    for instrument in instruments:
        if time.monotonic() >= deadline:
            break
        symbol = instrument["symbol"]
        slots_consumed += 1
        if symbol in blocked_symbols:
            stage_counts["stoplist_skipped"] += 1
            continue
        scanned += 1
        stage_counts["scanned"] += 1
        try:
            # Stage 1: request only D1 for the broad universe.
            stage_counts["d1_history_requested"] += 1
            request_started = time.monotonic()
            raw_d1 = fetch(symbol, "TIME_FRAME_D", d1_start)
            request_timings["d1_seconds"] += time.monotonic() - request_started
            d1, d1_quality = _clean_closed_bars(raw_d1, timeframe="D1", now=current)
            _attach_volumes(d1, raw_d1)
            if len(d1) < 55:
                stage_counts["insufficient_history"] += 1
                continue
            d1_age = current - d1[-1]["timestamp"]
            if d1_age < timedelta(0) or d1_age > timedelta(days=5):
                stale += 1
                stage_counts["stale_history"] += 1
                continue
            stage_counts["d1_history_valid"] += 1
            trigger = _daily_trigger(d1)
            if not trigger:
                stage_counts["no_d1_trigger"] += 1
                continue
            stage_counts["d1_trigger_found"] += 1

            # Stage 2: fetch H1 only after a valid, fresh D1 trigger.
            if time.monotonic() >= deadline:
                break
            stage_counts["h1_history_requested"] += 1
            request_started = time.monotonic()
            raw_h1 = fetch(symbol, "TIME_FRAME_H1", h1_start)
            request_timings["h1_seconds"] += time.monotonic() - request_started
            h1, h1_quality = _clean_closed_bars(raw_h1, timeframe="H1", now=current)
            if len(h1) < 55:
                stage_counts["insufficient_history"] += 1
                continue
            h1_age = current - h1[-1]["timestamp"]
            if h1_age < timedelta(0) or h1_age > timedelta(hours=72):
                stale += 1
                stage_counts["stale_history"] += 1
                continue
            history_ok += 1
            stage_counts["fresh_history"] += 1
            stage_counts["h1_history_valid"] += 1
            confirmation = analyze_technical_confirmation(raw_h1, raw_d1, trigger["direction"], now=current)
            if not (confirmation.get("h1_confirmed") and confirmation.get("trend_confirmed")):
                stage_counts["h1_or_d1_confirmation_failed"] += 1
                filter_observations.append(_filter_observation(
                    instrument, trigger, h1, current,
                    rejected_at="h1_d1_confirmation",
                    rejection_reason="h1_or_d1_trend_confirmation_failed",
                ))
                continue
            activity_ratio = trigger.get("volume_ratio_20d")
            if activity_ratio is None or activity_ratio < min_volume_ratio:
                low_activity += 1
                stage_counts["low_activity_failed"] += 1
                filter_observations.append(_filter_observation(
                    instrument, trigger, h1, current,
                    rejected_at="relative_volume",
                    rejection_reason="volume_ratio_20d_missing_or_below_threshold",
                    liquidity_metrics={"minimum_volume_ratio_20d": min_volume_ratio},
                ))
                continue
            plan = {"available": False, "reason": "quote_budget_not_available"}
            if time.monotonic() < deadline - 3:
                try:
                    stage_counts["quote_requested"] += 1
                    quote_started = time.monotonic()
                    quote = fetch_quote(symbol)
                    request_timings["quote_seconds"] += time.monotonic() - quote_started
                    plan = _trade_plan_from_quote(raw_h1, quote, trigger["direction"], now=datetime.now(timezone.utc), raw_d1=raw_d1, trigger=trigger, instrument=symbol)
                except Exception as quote_exc:
                    error_text = f"{type(quote_exc).__name__}: {str(quote_exc)[:180]}"
                    errors.append({"symbol": symbol, "error": f"quote {error_text}"})
                    not_found = "symbols are not found" in str(quote_exc).lower() or "symbol not found" in str(quote_exc).lower()
                    stoplist_observations.append({
                        **instrument, "reason": "finam_instrument_not_found" if not_found else "quote_api_error",
                        "permanent_eligible": not_found, "quarantine_minutes": 360 if not_found else 30,
                        "evidence": {"error": error_text},
                    })
            _attach_volumes(h1, raw_h1)
            recent_volumes = [bar.get("volume") for bar in h1[-20:]]
            positive_volumes = [value for value in recent_volumes if value is not None and value > 0]
            active_h1_bars = len(positive_volumes)
            median_h1_volume = median(positive_volumes) if positive_volumes else None
            try:
                max_spread_pct = float(os.getenv("RESEARCH_MAX_SPREAD_PCT", "0.5"))
            except ValueError:
                max_spread_pct = 0.5
            try:
                min_active_h1_bars = max(1, min(20, int(os.getenv("RESEARCH_MIN_ACTIVE_H1_BARS", "15"))))
            except ValueError:
                min_active_h1_bars = 15
            spread_pct = plan.get("spread_pct") if plan.get("available") else None
            if plan.get("available") is not True:
                stage_counts["quote_or_plan_unavailable"] += 1
                reason = plan.get("reason")
                if reason in {
                    "stale_or_future_quote", "invalid_two_sided_quote",
                    "quote_missing_bid_ask_or_timestamp",
                }:
                    stoplist_observations.append({
                        **instrument, "reason": reason, "permanent_eligible": True,
                        "quarantine_minutes": 360,
                        "evidence": {key: plan.get(key) for key in ("quote_age_seconds", "bid", "ask") if plan.get(key) is not None},
                    })
            liquidity_ok = (
                plan.get("available") is True
                and spread_pct is not None and spread_pct <= max_spread_pct
                and active_h1_bars >= min_active_h1_bars
                and median_h1_volume is not None and median_h1_volume > 0
            )
            if liquidity_ok:
                stage_counts["liquidity_passed"] += 1
                recovered_symbols.append(symbol)
            else:
                stage_counts["liquidity_failed"] += 1
                failure_reason = plan.get("reason") or technical_reason(
                    plan, active_h1_bars, median_h1_volume, spread_pct,
                    max_spread_pct, min_active_h1_bars
                )
                if failure_reason in {
                    "spread_missing_or_above_threshold",
                    "insufficient_active_h1_bars",
                    "median_h1_volume_missing_or_zero",
                }:
                    stoplist_observations.append({
                        **instrument, "reason": failure_reason,
                        "permanent_eligible": True, "quarantine_minutes": 360,
                        "evidence": {
                            "spread_pct": spread_pct, "active_h1_bars": active_h1_bars,
                            "median_positive_h1_volume": median_h1_volume,
                            "max_spread_pct": max_spread_pct,
                            "minimum_active_h1_bars": min_active_h1_bars,
                        },
                    })
            filter_observations.append(_filter_observation(
                instrument, trigger, h1, current,
                rejected_at=None if liquidity_ok else "quote_liquidity_or_trade_plan",
                rejection_reason=None if liquidity_ok else plan.get("reason") or technical_reason(plan, active_h1_bars, median_h1_volume, spread_pct, max_spread_pct, min_active_h1_bars),
                trade_plan=plan,
                liquidity_metrics={
                    "spread_pct": spread_pct,
                    "active_h1_bars": active_h1_bars,
                    "median_positive_h1_volume": median_h1_volume,
                    "max_spread_pct": max_spread_pct,
                    "minimum_active_h1_bars": min_active_h1_bars,
                },
            ))
            technical = {
                "h1_confirmed": True,
                "trend_confirmed": True,
                "liquidity_confirmed": liquidity_ok,
                "liquidity_metrics": {
                    "spread_pct": spread_pct,
                    "max_spread_pct": max_spread_pct,
                    "active_h1_bars": active_h1_bars,
                    "h1_bars_checked": min(20, len(h1)),
                    "minimum_active_h1_bars": min_active_h1_bars,
                    "median_positive_h1_volume": round(median_h1_volume, 8) if median_h1_volume is not None else None,
                    "reason": None if liquidity_ok else "Спред или активность H1 не прошли консервативную проверку",
                },
                "reasons": [
                    "H1 и D1 подтверждают направление",
                    "Ликвидность подтверждается только при свежей двусторонней котировке, спреде не выше порога и активности H1",
                ],
            }
            candidates.append({
                **instrument, **trigger,
                "trade_plan": plan,
                "technical_confirmation": technical,
                "status": "technical_candidate_not_trade_approved",
                "h1_confirmed": True, "d1_trend_confirmed": True,
                "h1_bars": len(h1), "d1_bars": len(d1),
                "last_h1_at": h1[-1]["timestamp"].isoformat(),
                "last_d1_at": d1[-1]["timestamp"].isoformat(),
                "data_quality": {"h1": h1_quality, "d1": d1_quality},
            })
        except Exception as exc:
            stage_counts["scan_errors"] += 1
            errors.append({"symbol": symbol, "error": f"{type(exc).__name__}: {str(exc)[:240]}"})

    elapsed = round(time.monotonic() - started, 2)
    complete = slots_consumed == len(instruments)
    try:
        reported_max_spread_pct = float(os.getenv("RESEARCH_MAX_SPREAD_PCT", "0.5"))
    except ValueError:
        reported_max_spread_pct = 0.5
    try:
        reported_min_active_h1_bars = max(1, min(20, int(os.getenv("RESEARCH_MIN_ACTIVE_H1_BARS", "15"))))
    except ValueError:
        reported_min_active_h1_bars = 15
    candidates.sort(key=lambda item: (
        item.get("volume_ratio_20d") or 0, abs(item.get("daily_momentum_pct") or 0)
    ), reverse=True)
    return {
        "mode": "read_only_h1_d1_market_discovery",
        "status": "COMPLETE" if complete else "PARTIAL_BUDGET_REACHED",
        "created_at": current.isoformat(),
        "universe_total": len(instruments), "instruments_scanned": scanned,
        "universe_slots_consumed": slots_consumed,
        "instrument_stoplist": {
            "active_entries_at_scan_start": len(blocked_symbols),
            "skipped_this_run": stage_counts["stoplist_skipped"],
            "observations": stoplist_observations,
            "recovered_symbols": sorted(set(recovered_symbols)),
        },
        "history_valid_and_fresh": history_ok, "stale_or_old_history": stale,
        "errors_count": len(errors), "errors_sample": errors[:25],
        "low_activity_candidates_rejected": low_activity,
        "filter_stage_counts": stage_counts,
        "filter_observations": filter_observations[:100],
        "filter_observations_truncated": len(filter_observations) > 100,
        "minimum_volume_ratio_20d": min_volume_ratio,
        "liquidity_gate": {
            "max_spread_pct": reported_max_spread_pct,
            "minimum_active_h1_bars": reported_min_active_h1_bars,
            "window_h1_bars": 20,
        },
        "candidates_count": len(candidates), "candidates": candidates,
        "elapsed_seconds": elapsed, "budget_seconds": budget_seconds,
        "request_spacing_seconds": request_spacing_seconds,
        "http_429_retry": {"max_attempts": 4, "backoff_seconds": [2, 4, 8], "retry_after_honored": True},
        "history_windows": {"D1_days": 120, "H1_days": 30},
        "scan_strategy": "D1_FIRST_THEN_H1_ON_DAILY_TRIGGER",
        "request_counts": {
            "d1_history": stage_counts["d1_history_requested"],
            "h1_history": stage_counts["h1_history_requested"],
            "quotes": stage_counts["quote_requested"],
        },
        "request_timings_seconds": {key: round(value, 3) for key, value in request_timings.items()},
        "capabilities_used": {
            "finam_active_instrument_directory": True, "finam_h1_d1_history": True,
            "ai_agents": False, "telegram": False, "virtual_trades": False,
            "real_orders_enabled": False,
        },
        "qualification": (
            "Technical candidates only: D1 breakout or momentum/volume trigger plus closed H1/D1 confirmation. "
            "Adaptive plans use H1 swing structure for stops and D1 swing levels or regime-scaled ATR projections for targets. "
            "Filter observations preserve triggered ideas rejected at later gates for forward outcome analysis. "
            "Plans are not AI-approved, not trade-approved, and never place orders. "
            "No order-book depth or monetary liquidity is inferred."
        ),
    }
