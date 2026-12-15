"""Carver forecast combination and causal FDM estimation.

Correlation inputs are weekly capped rule forecasts pooled across instruments.
The caller must construct the weekly pooled observations without future data.
"""
from __future__ import annotations

import math


def _pearson(x: list[float], y: list[float]) -> float:
    if len(x) != len(y) or len(x) < 2:
        raise ValueError("correlation requires at least two paired observations")
    mx = sum(x) / len(x)
    my = sum(y) / len(y)
    dx = [v - mx for v in x]
    dy = [v - my for v in y]
    sx = sum(v * v for v in dx)
    sy = sum(v * v for v in dy)
    if sx <= 0.0 or sy <= 0.0:
        raise ValueError("cannot estimate correlation for a constant forecast series")
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(dx, dy)) / math.sqrt(sx * sy)))


def forecast_correlation_matrix(
    observations: list[dict[str, float]],
    rule_names: list[str],
    *,
    floor_at_zero: bool = True,
) -> list[list[float]]:
    """Estimate pairwise forecast correlations from complete pooled observations."""
    if len(observations) < 2 or not rule_names:
        raise ValueError("insufficient forecast observations or rules")
    columns = []
    for name in rule_names:
        values = [float(row[name]) for row in observations]
        if any(not math.isfinite(value) for value in values):
            raise ValueError("forecast observations must be finite")
        columns.append(values)
    matrix = []
    for i, left in enumerate(columns):
        row = []
        for j, right in enumerate(columns):
            corr = 1.0 if i == j else _pearson(left, right)
            if floor_at_zero and i != j:
                corr = max(0.0, corr)
            row.append(corr)
        matrix.append(row)
    return matrix


def forecast_diversification_multiplier(
    correlation: list[list[float]],
    weights: list[float],
    *,
    maximum: float = 2.5,
) -> float:
    """FDM = min(1/sqrt(w' C w), maximum), with non-negative correlations."""
    n = len(weights)
    if n == 0 or len(correlation) != n or any(len(row) != n for row in correlation):
        raise ValueError("correlation matrix and weights dimensions differ")
    if any(not math.isfinite(float(w)) or w < 0 for w in weights):
        raise ValueError("forecast weights must be finite and non-negative")
    if not math.isclose(sum(weights), 1.0, abs_tol=1e-9):
        raise ValueError("forecast weights must sum to one")
    if not math.isfinite(maximum) or maximum < 1.0:
        raise ValueError("FDM maximum must be at least one")
    variance = 0.0
    for i in range(n):
        for j in range(n):
            corr = float(correlation[i][j])
            if not math.isfinite(corr) or corr < 0.0 or corr > 1.0:
                raise ValueError("FDM correlations must be finite and in [0, 1]")
            if i == j and not math.isclose(corr, 1.0, abs_tol=1e-9):
                raise ValueError("correlation matrix diagonal must equal one")
            if not math.isclose(corr, float(correlation[j][i]), abs_tol=1e-9):
                raise ValueError("correlation matrix must be symmetric")
            variance += weights[i] * corr * weights[j]
    if variance <= 0.0:
        raise ValueError("forecast portfolio variance must be positive")
    return min(1.0 / math.sqrt(variance), maximum)


def combine_forecasts(
    forecasts: dict[str, float],
    weights: dict[str, float],
    fdm: float,
    *,
    cap: float = 20.0,
) -> float:
    """Weighted average of capped component forecasts, multiplied by FDM and capped."""
    if set(forecasts) != set(weights) or not forecasts:
        raise ValueError("forecast and weight keys must match and be non-empty")
    if any(not math.isfinite(float(value)) or abs(float(value)) > 20.0 for value in forecasts.values()):
        raise ValueError("component forecasts must be finite and already capped at +/-20")
    ordered_weights = [float(weights[name]) for name in forecasts]
    if any(not math.isfinite(w) or w < 0 for w in ordered_weights):
        raise ValueError("forecast weights must be finite and non-negative")
    if not math.isclose(sum(ordered_weights), 1.0, abs_tol=1e-9):
        raise ValueError("forecast weights must sum to one")
    if not math.isfinite(fdm) or fdm < 1.0 or fdm > 2.5:
        raise ValueError("FDM must be between 1 and 2.5")
    if not math.isfinite(cap) or cap <= 0:
        raise ValueError("forecast cap must be positive")
    raw = sum(float(forecasts[name]) * float(weights[name]) for name in forecasts)
    return max(-cap, min(cap, raw * fdm))


def expanding_fdm(
    pooled_weekly_forecasts: list[dict[str, float]],
    rule_names: list[str],
    weights: dict[str, float],
    *,
    min_periods: int = 20,
    maximum: float = 2.5,
    smoothing_span: int = 125,
) -> list[dict]:
    """Causal expanding FDM; each date uses only earlier weekly pooled observations.

    The first min_periods observations are warm-up. FDM estimates are then
    exponentially smoothed in weekly observation space. This is a research
    implementation of the author's documented pooled/weekly/expanding approach.
    """
    if set(rule_names) != set(weights) or not rule_names:
        raise ValueError("rule names and forecast weights must match")
    weight_values = [float(weights[name]) for name in rule_names]
    if any(w < 0 or not math.isfinite(w) for w in weight_values) or not math.isclose(sum(weight_values), 1.0, abs_tol=1e-9):
        raise ValueError("forecast weights must be non-negative and sum to one")
    if min_periods < 2 or smoothing_span < 1:
        raise ValueError("min_periods must be >= 2 and smoothing_span must be positive")
    alpha = 2.0 / (smoothing_span + 1.0)
    smoothed = 1.0
    result = []
    for index, current in enumerate(pooled_weekly_forecasts):
        if any(name not in current for name in rule_names):
            raise ValueError("weekly forecast row is missing a rule")
        history = pooled_weekly_forecasts[:index]
        if len(history) < min_periods:
            result.append({"fdm": 1.0, "raw_fdm": 1.0, "observations": len(history), "warmup": True})
            continue
        corr = forecast_correlation_matrix(history, rule_names, floor_at_zero=True)
        raw = forecast_diversification_multiplier(corr, weight_values, maximum=maximum)
        smoothed = alpha * raw + (1.0 - alpha) * smoothed
        result.append({"fdm": smoothed, "raw_fdm": raw, "observations": len(history), "warmup": False})
    return result
