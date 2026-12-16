"""Causal market-regime labels for adaptive MOEX strategy research.

Labels use only data available at each close. They are research descriptors,
not trade signals and not evidence that a strategy is profitable in a regime.
"""
from __future__ import annotations

import math
import statistics


REGIME_RULES = {
    "high_volatility": "20-session realized volatility >= 1.5x prior 60-session median",
    "low_volatility": "20-session realized volatility <= 0.7x prior 60-session median",
    "trending_up": "absolute 20-session return / (20-session volatility * sqrt(20)) >= 1.0, positive",
    "trending_down": "absolute 20-session return / (20-session volatility * sqrt(20)) >= 1.0, negative",
    "range": "otherwise",
}


def classify_market_regimes(
    rows: list[dict],
    *,
    vol_window: int = 20,
    reference_window: int = 60,
    high_vol_ratio: float = 1.5,
    low_vol_ratio: float = 0.7,
    trend_threshold: float = 1.0,
) -> list[dict]:
    """Return one causal regime label per row, based on adjusted_close.

    The reference volatility distribution excludes the current observation.
    Early rows are marked insufficient_history instead of guessed.
    """
    if vol_window < 2 or reference_window < 2:
        raise ValueError("vol_window and reference_window must be >= 2")
    if not 0 < low_vol_ratio < 1 < high_vol_ratio:
        raise ValueError("volatility ratios must satisfy 0 < low < 1 < high")

    closes = [float(row["adjusted_close"]) for row in rows]
    if any(not math.isfinite(value) or value <= 0 for value in closes):
        raise ValueError("adjusted_close values must be finite and positive")

    returns = [0.0]
    for previous, current in zip(closes, closes[1:]):
        returns.append(math.log(current / previous))

    volatilities: list[float | None] = [None] * len(rows)
    for i in range(vol_window, len(rows)):
        sample = returns[i - vol_window + 1:i + 1]
        volatilities[i] = statistics.stdev(sample)

    labels = []
    for i in range(len(rows)):
        if i < max(vol_window, reference_window + vol_window):
            labels.append({
                "date": rows[i].get("date"),
                "regime": "insufficient_history",
                "volatility_ratio": None,
                "trend_strength": None,
            })
            continue

        current_vol = volatilities[i]
        prior_vols = [
            value for value in volatilities[i - reference_window:i]
            if value is not None and value > 0
        ]
        if current_vol is None or current_vol <= 0 or len(prior_vols) < reference_window // 2:
            regime = "insufficient_history"
            vol_ratio = None
            trend_strength = None
        else:
            median_vol = statistics.median(prior_vols)
            vol_ratio = current_vol / median_vol if median_vol else None
            trend_return = sum(returns[i - vol_window + 1:i + 1])
            trend_strength = abs(trend_return) / (current_vol * math.sqrt(vol_window))
            if vol_ratio is not None and vol_ratio >= high_vol_ratio:
                regime = "high_volatility"
            elif vol_ratio is not None and vol_ratio <= low_vol_ratio:
                regime = "low_volatility"
            elif trend_strength >= trend_threshold:
                regime = "trending_up" if trend_return > 0 else "trending_down"
            else:
                regime = "range"

        labels.append({
            "date": rows[i].get("date"),
            "regime": regime,
            "volatility_ratio": round(vol_ratio, 6) if vol_ratio is not None else None,
            "trend_strength": round(trend_strength, 6) if trend_strength is not None else None,
        })
    return labels
