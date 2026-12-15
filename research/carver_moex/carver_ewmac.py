"""Robert Carver Systematic Trading EWMAC forecast calculations.

Independent implementation of the author's public chapter-7/appendix-B example.
This module calculates forecasts only; it does not size positions or place orders.
"""
from __future__ import annotations

import math

# Table 49 values from the author's public Systematic Trading example code.
EWMAC_RULES = {
    (2, 8): 10.6,
    (4, 16): 7.5,
    (8, 32): 5.3,
    (16, 64): 3.75,
    (32, 128): 2.65,
    (64, 256): 1.87,
}
VOLATILITY_SPAN = 25
FORECAST_CAP = 20.0


def _ewma_adjusted(values: list[float], span: int) -> list[float]:
    """Pandas-style adjust=True EWMA mean, matching the author's example."""
    if span <= 0:
        raise ValueError("EWMA span must be positive")
    alpha = 2.0 / (span + 1.0)
    decay = 1.0 - alpha
    numerator = 0.0
    denominator = 0.0
    output = []
    for value in values:
        numerator = value + decay * numerator
        denominator = 1.0 + decay * denominator
        output.append(numerator / denominator)
    return output


def _ewma_std_unbiased(values: list[float], span: int) -> list[float | None]:
    """Adjusted EWMA standard deviation with the unbiased weighted correction."""
    if span <= 0:
        raise ValueError("EWMA span must be positive")
    alpha = 2.0 / (span + 1.0)
    decay = 1.0 - alpha
    sum_w = sum_w2 = sum_wx = sum_wx2 = 0.0
    output: list[float | None] = []
    for value in values:
        sum_w = 1.0 + decay * sum_w
        sum_w2 = 1.0 + (decay * decay) * sum_w2
        sum_wx = value + decay * sum_wx
        sum_wx2 = value * value + decay * sum_wx2
        mean = sum_wx / sum_w
        correction = 1.0 - sum_w2 / (sum_w * sum_w)
        if correction <= 0.0:
            output.append(None)
            continue
        variance = (sum_wx2 / sum_w - mean * mean) / correction
        output.append(math.sqrt(max(variance, 0.0)))
    return output


def calculate_ewmac_forecasts(
    closes: list[float],
    *,
    rules: dict[tuple[int, int], float] | None = None,
    volatility_span: int = VOLATILITY_SPAN,
    forecast_cap: float = FORECAST_CAP,
) -> dict:
    """Return raw, volatility-adjusted, scaled and capped EWMAC forecasts.

    At date t, every value uses closes up to and including t only. Forecasts
    are None until a valid volatility estimate exists. Price input must be a
    causal, consistently constructed futures price series.
    """
    if len(closes) < 2:
        raise ValueError("at least two closes are required")
    if any(not math.isfinite(float(x)) or float(x) <= 0 for x in closes):
        raise ValueError("closes must be finite positive numbers")
    if volatility_span <= 0 or not math.isfinite(forecast_cap) or forecast_cap <= 0:
        raise ValueError("volatility span and forecast cap must be positive")

    selected_rules = EWMAC_RULES if rules is None else rules
    if not selected_rules:
        raise ValueError("at least one EWMAC rule is required")

    prices = [float(x) for x in closes]
    price_changes = [0.0] + [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    # The first price difference is undefined (price.shift(1)); do not inject\n    # a synthetic zero return into the volatility estimator.\n    volatility = [None] + _ewma_std_unbiased(price_changes[1:], volatility_span)\n    forecasts = {}

    for (fast_span, slow_span), scalar in selected_rules.items():
        if fast_span <= 0 or slow_span <= fast_span:
            raise ValueError("EWMAC requires 0 < fast span < slow span")
        if not math.isfinite(float(scalar)) or float(scalar) <= 0:
            raise ValueError("forecast scalar must be finite and positive")
        fast = _ewma_adjusted(prices, fast_span)
        slow = _ewma_adjusted(prices, slow_span)
        raw = [f - s for f, s in zip(fast, slow)]
        vol_adjusted: list[float | None] = []
        scaled: list[float | None] = []
        capped: list[float | None] = []
        for raw_value, vol in zip(raw, volatility):
            if vol is None or vol <= 0.0:
                vol_adjusted.append(None)
                scaled.append(None)
                capped.append(None)
                continue
            adjusted = raw_value / vol
            value = adjusted * float(scalar)
            vol_adjusted.append(adjusted)
            scaled.append(value)
            capped.append(max(-forecast_cap, min(forecast_cap, value)))
        key = f"ewmac_{fast_span}_{slow_span}"
        forecasts[key] = {
            "fast_span": fast_span,
            "slow_span": slow_span,
            "forecast_scalar": float(scalar),
            "raw_ewmac": raw,
            "price_volatility": volatility,
            "volatility_adjusted": vol_adjusted,
            "scaled_forecast": scaled,
            "capped_forecast": capped,
        }

    return {
        "method": "Robert Carver Systematic Trading EWMAC forecast",
        "volatility_span": volatility_span,
        "forecast_cap": forecast_cap,
        "forecast_scale_target_abs_mean": 10.0,
        "rules": forecasts,
        "limitations": [
            "Forecast calculation only; no forecast combination, position sizing or portfolio risk targeting.",
            "Forecast scalars are the fixed Table 49 values in the author's public Systematic Trading example code.",
            "The adjusted EWMA initialization and unbiased volatility estimator are explicitly documented implementation conventions.",
            "No claim that this three-instrument MOEX sample is sufficient to recalibrate or validate forecast scalars.",
        ],
    }
