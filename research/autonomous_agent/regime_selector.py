"""Causal two-axis market regime labels for MOEX strategy research."""
from __future__ import annotations

import math
import statistics


REGIME_RULES = {
    "trend_state": "20-session return divided by (20-session realized volatility * sqrt(20)); threshold +/-1.0",
    "volatility_state": "20-session realized volatility versus median of prior 60 volatility observations: high >=1.5x, low <=0.7x, otherwise normal",
    "composite_regime": "trend_state + volatility_state; descriptive bucket, not a trading signal",
}


def classify_market_regimes(
    rows: list[dict], *, vol_window: int = 20, reference_window: int = 60,
    high_vol_ratio: float = 1.5, low_vol_ratio: float = 0.7,
    trend_threshold: float = 1.0,
) -> list[dict]:
    if vol_window < 2 or reference_window < 2:
        raise ValueError("vol_window and reference_window must be >= 2")
    if not 0 < low_vol_ratio < 1 < high_vol_ratio:
        raise ValueError("volatility ratios must satisfy 0 < low < 1 < high")
    if trend_threshold <= 0:
        raise ValueError("trend_threshold must be positive")

    closes = [float(row["adjusted_close"]) for row in rows]
    if any(not math.isfinite(x) or x <= 0 for x in closes):
        raise ValueError("adjusted_close values must be finite and positive")
    returns = [0.0] + [math.log(b / a) for a, b in zip(closes, closes[1:])]
    vols: list[float | None] = [None] * len(rows)
    for i in range(vol_window, len(rows)):
        vols[i] = statistics.stdev(returns[i-vol_window+1:i+1])

    output = []
    warmup = reference_window + vol_window
    for i, row in enumerate(rows):
        if i < warmup:
            output.append({"date": row.get("date"), "trend_state": "insufficient_history",
                           "volatility_state": "insufficient_history",
                           "composite_regime": "insufficient_history",
                           "volatility_ratio": None, "trend_strength": None})
            continue
        current = vols[i]
        prior = [v for v in vols[i-reference_window:i] if v is not None and v > 0]
        if current is None or current <= 0 or len(prior) < reference_window // 2:
            trend, volatility, ratio, strength = "insufficient_history", "insufficient_history", None, None
        else:
            median = statistics.median(prior)
            ratio = current / median if median else None
            window_return = sum(returns[i-vol_window+1:i+1])
            strength = abs(window_return) / (current * math.sqrt(vol_window))
            trend = ("trending_up" if window_return > 0 else "trending_down") if strength >= trend_threshold else "range"
            volatility = ("high" if ratio >= high_vol_ratio else
                          "low" if ratio <= low_vol_ratio else "normal")
        composite = f"{trend}_{volatility}" if trend != "insufficient_history" else "insufficient_history"
        output.append({"date": row.get("date"), "trend_state": trend,
                       "volatility_state": volatility, "composite_regime": composite,
                       "volatility_ratio": round(ratio, 6) if ratio is not None else None,
                       "trend_strength": round(strength, 6) if strength is not None else None})
    return output
