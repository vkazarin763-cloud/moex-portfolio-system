from __future__ import annotations

import math
import os
import time
from statistics import median
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from signal_hub.technical_confirmation import _clean_closed_bars, analyze_technical_confirmation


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


def _trade_plan_from_quote(raw_h1, quote, direction, *, now):
    """Build a shadow-only ATR plan from a fresh two-sided Finam quote and closed H1 bars."""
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

    bars, quality = _clean_closed_bars(raw_h1, timeframe="H1", now=now)
    if len(bars) < 20:
        return {"available": False, "reason": "insufficient_closed_h1_history", "h1_bars_used": len(bars), "data_quality": quality}
    ranges = []
    for i, bar in enumerate(bars):
        intraday = bar["high"] - bar["low"]
        if i == 0:
            ranges.append(intraday)
        else:
            prev = bars[i - 1]["close"]
            ranges.append(max(intraday, abs(bar["high"] - prev), abs(bar["low"] - prev)))
    atr = sum(ranges[-14:]) / 14
    if not math.isfinite(atr) or atr <= 0:
        return {"available": False, "reason": "invalid_h1_atr", "data_quality": quality}
    sign = 1.0 if direction == "LONG" else -1.0
    risk = atr
    stop = entry - sign * risk
    targets = [entry + sign * risk * r for r in (1.5, 2.5, 3.0)]
    if stop <= 0 or any(target <= 0 for target in targets):
        return {"available": False, "reason": "calculated_levels_outside_positive_price_range", "data_quality": quality}
    return {
        "available": True,
        "method": "Finam ask/bid entry + closed H1 ATR(14)",
        "entry": round(entry, 8),
        "stop": round(stop, 8),
        "targets": [round(target, 8) for target in targets],
        "reward_risk": [1.5, 2.5, 3.0],
        "risk_distance": round(risk, 8),
        "atr_h1": round(atr, 8),
        "stop_distance_atr": 1.0,
        "quote_at": observed.isoformat(),
        "quote_age_seconds": round(age.total_seconds(), 1),
        "quote_last": quote.get("price"),
        "bid": bid,
        "ask": ask,
        "spread_pct": round(spread_pct, 5),
        "last_closed_h1_at": bars[-1]["timestamp"].isoformat(),
        "h1_bars_used": len(bars),
        "data_quality": quality,
        "approval": "not_ai_reviewed",
        "execution": "virtual_shadow_only",
    }


def scan_history(client, instruments: list[dict[str, Any]], *,
                 now: datetime | None = None, budget_seconds: int = 900,
                 request_spacing_seconds: float = 0.32,
                 min_volume_ratio: float = 0.20) -> dict[str, Any]:
    """Read-only broad-market H1/D1 discovery; no plans, persistence or orders."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    started, deadline = time.monotonic(), time.monotonic() + max(1, budget_seconds)
    candidates, errors = [], []
    stale = history_ok = scanned = low_activity = 0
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
        scanned += 1
        try:
            raw_h1 = fetch(symbol, "TIME_FRAME_H1", h1_start)
            raw_d1 = fetch(symbol, "TIME_FRAME_D", d1_start)
            h1, h1_quality = _clean_closed_bars(raw_h1, timeframe="H1", now=current)
            d1, d1_quality = _clean_closed_bars(raw_d1, timeframe="D1", now=current)
            _attach_volumes(d1, raw_d1)
            if len(h1) < 55 or len(d1) < 55:
                continue
            h1_age, d1_age = current - h1[-1]["timestamp"], current - d1[-1]["timestamp"]
            if h1_age < timedelta(0) or h1_age > timedelta(hours=72):
                stale += 1
                continue
            if d1_age < timedelta(0) or d1_age > timedelta(days=5):
                stale += 1
                continue
            history_ok += 1
            trigger = _daily_trigger(d1)
            if not trigger:
                continue
            confirmation = analyze_technical_confirmation(raw_h1, raw_d1, trigger["direction"], now=current)
            if not (confirmation.get("h1_confirmed") and confirmation.get("trend_confirmed")):
                continue
            activity_ratio = trigger.get("volume_ratio_20d")
            if activity_ratio is None or activity_ratio < min_volume_ratio:
                low_activity += 1
                continue
            plan = {"available": False, "reason": "quote_budget_not_available"}
            if time.monotonic() < deadline - 3:
                try:
                    plan = _trade_plan_from_quote(raw_h1, fetch_quote(symbol), trigger["direction"], now=datetime.now(timezone.utc))
                except Exception as quote_exc:
                    errors.append({"symbol": symbol, "error": f"quote {type(quote_exc).__name__}: {str(quote_exc)[:180]}"})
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
            liquidity_ok = (
                plan.get("available") is True
                and spread_pct is not None and spread_pct <= max_spread_pct
                and active_h1_bars >= min_active_h1_bars
                and median_h1_volume is not None and median_h1_volume > 0
            )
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
            errors.append({"symbol": symbol, "error": f"{type(exc).__name__}: {str(exc)[:240]}"})

    elapsed = round(time.monotonic() - started, 2)
    complete = scanned == len(instruments)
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
        "history_valid_and_fresh": history_ok, "stale_or_old_history": stale,
        "errors_count": len(errors), "errors_sample": errors[:25],
        "low_activity_candidates_rejected": low_activity,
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
        "history_windows": {"H1_days": 30, "D1_days": 120},
        "capabilities_used": {
            "finam_active_instrument_directory": True, "finam_h1_d1_history": True,
            "ai_agents": False, "telegram": False, "virtual_trades": False,
            "real_orders_enabled": False,
        },
        "qualification": (
            "Technical candidates only: D1 breakout or momentum/volume trigger plus "
            "closed H1 and D1 trend confirmation. Individual shadow plans use fresh Finam "
            "ask/bid and closed H1 ATR(14), with a 1 ATR stop and 1.5R/2.5R/3R targets. "
            "Plans are not AI-approved, not trade-approved, and never place orders. "
            "No order-book depth or monetary liquidity is inferred."
        ),
    }
