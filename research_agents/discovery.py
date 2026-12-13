from __future__ import annotations

import math
import time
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

    for instrument in instruments:
        if time.monotonic() >= deadline:
            break
        symbol = instrument["symbol"]
        scanned += 1
        try:
            raw_h1 = client.historical_bars(symbol, "TIME_FRAME_H1", h1_start, current)
            raw_d1 = client.historical_bars(symbol, "TIME_FRAME_D", d1_start, current)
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
            candidates.append({
                **instrument, **trigger,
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
            "closed H1 and D1 trend confirmation. No quote freshness, spread, liquidity, "
            "individual entry/stop/targets, AI approval, or trade approval is performed."
        ),
    }
