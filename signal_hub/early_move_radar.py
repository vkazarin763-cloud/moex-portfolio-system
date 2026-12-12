from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any

MAX_QUOTE_AGE_SECONDS = 15 * 60


def _number(value: Any) -> float | None:
    if isinstance(value, dict):
        value = value.get("value")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _timestamp(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def analyze_early_move(
    h1_bars: list[dict[str, Any]],
    quote: dict[str, Any],
    *,
    now: datetime,
) -> dict[str, Any]:
    """Detect compression/volume/range-edge setups from already-fetched Finam data.

    This is an informational radar, not a trade approval. It performs no network calls.
    """
    current = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)

    try:
        observed_at = _timestamp(quote.get("observed_at"))
        quote_age = (current - observed_at).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return {"status": "unavailable", "reason": "invalid_quote_timestamp"}
    if quote_age < -120 or quote_age > MAX_QUOTE_AGE_SECONDS:
        return {"status": "unavailable", "reason": "stale_or_future_quote",
                "quote_age_seconds": round(quote_age, 1)}

    price = _number(quote.get("price"))
    if price is None or price <= 0:
        return {"status": "unavailable", "reason": "invalid_quote_price"}

    clean: dict[datetime, dict[str, float]] = {}
    for raw in h1_bars or []:
        try:
            stamp = _timestamp(raw["timestamp"])
            if raw.get("is_data_snapshot") is True or stamp + timedelta(hours=1) > current:
                continue
            values = {key: _number(raw.get(key)) for key in ("open", "high", "low", "close", "volume")}
            if any(values[key] is None for key in ("open", "high", "low", "close")):
                continue
            candle = {key: float(value) for key, value in values.items() if value is not None}
            if candle["low"] <= 0 or candle["high"] < max(candle["open"], candle["close"], candle["low"]):
                continue
            if candle["low"] > min(candle["open"], candle["close"], candle["high"]):
                continue
            if candle["high"] <= candle["low"]:
                continue
            clean[stamp] = candle
        except (KeyError, TypeError, ValueError, OverflowError):
            continue

    bars = [clean[key] for key in sorted(clean)]
    if len(bars) < 25:
        return {"status": "unavailable", "reason": "need_25_closed_valid_h1_bars",
                "closed_h1_bars": len(bars)}

    # The latest completed candle is checked for a confirmed close outside the
    # preceding 20-candle range. Compression uses the six candles before it.
    reference = bars[-21:-1]
    recent = bars[-7:-1]
    baseline = bars[-25:-7]
    if len(reference) != 20 or len(recent) != 6 or len(baseline) != 18:
        return {"status": "unavailable", "reason": "insufficient_reference_window"}

    range_high = max(bar["high"] for bar in reference)
    range_low = min(bar["low"] for bar in reference)
    if range_high <= range_low or range_low <= 0:
        return {"status": "unavailable", "reason": "invalid_reference_range"}

    recent_ranges = [(bar["high"] - bar["low"]) / bar["close"] for bar in recent]
    baseline_ranges = [(bar["high"] - bar["low"]) / bar["close"] for bar in baseline]
    recent_range = sum(recent_ranges) / len(recent_ranges)
    baseline_range = sum(baseline_ranges) / len(baseline_ranges)
    compression_ratio = recent_range / baseline_range if baseline_range > 0 else None

    recent_volumes = [bar.get("volume") for bar in bars[-4:-1]]
    baseline_volumes = [bar.get("volume") for bar in bars[-19:-4]]
    valid_recent = [value for value in recent_volumes if value is not None and value > 0]
    valid_baseline = [value for value in baseline_volumes if value is not None and value > 0]
    volume_ratio = (
        median(valid_recent) / median(valid_baseline)
        if len(valid_recent) >= 2 and len(valid_baseline) >= 5 and median(valid_baseline) > 0
        else None
    )

    upper_distance_pct = abs(range_high - price) / price * 100
    lower_distance_pct = abs(price - range_low) / price * 100
    direction = "LONG" if upper_distance_pct <= lower_distance_pct else "SHORT"
    edge_distance_pct = min(upper_distance_pct, lower_distance_pct)
    compression = compression_ratio is not None and compression_ratio <= 0.70
    volume_expansion = volume_ratio is not None and volume_ratio >= 1.25
    near_edge = edge_distance_pct <= 0.80
    score = (40 if compression else 0) + (30 if volume_expansion else 0) + (30 if near_edge else 0)

    last_close = bars[-1]["close"]
    if last_close > range_high and price > range_high:
        stage = "TRIGGER"
        direction = "LONG"
    elif last_close < range_low and price < range_low:
        stage = "TRIGGER"
        direction = "SHORT"
    elif compression and volume_expansion and edge_distance_pct <= 0.35:
        stage = "READY"
    elif compression and (volume_expansion or near_edge):
        stage = "EARLY"
    else:
        stage = "NONE"

    return {
        "status": "detected" if stage != "NONE" else "no_setup",
        "stage": stage,
        "direction": direction if stage != "NONE" else None,
        "score": score,
        "price": price,
        "reference_high": round(range_high, 8),
        "reference_low": round(range_low, 8),
        "edge_distance_pct": round(edge_distance_pct, 4),
        "compression_ratio": round(compression_ratio, 4) if compression_ratio is not None else None,
        "volume_ratio": round(volume_ratio, 4) if volume_ratio is not None else None,
        "closed_h1_bars": len(bars),
        "last_closed_h1_at": bars[-1] and max(clean).isoformat(),
        "quote_age_seconds": round(quote_age, 1),
        "evidence": {
            "range_compressed": compression,
            "volume_expansion": volume_expansion,
            "near_20_bar_edge": near_edge,
            "closed_h1_breakout": stage == "TRIGGER",
        },
        "meaning": "Informational early-move radar; not an approved trade or probability of profit.",
    }
