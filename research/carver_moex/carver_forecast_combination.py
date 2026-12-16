"""Carver forecast combination and causal FDM estimation.

Correlation inputs are weekly capped rule forecasts pooled across instruments.
The caller must construct the weekly pooled observations without future data.
"""
from __future__ import annotations

import math


def _weekly_alpha_from_daily_span(daily_span: int, sessions_per_week: int = 5) -> float:
    """Convert a business-day EWMA span to its equivalent weekly-step alpha."""
    if daily_span < 1 or sessions_per_week < 1:
        raise ValueError("daily span and sessions per week must be positive")
    daily_alpha = 2.0 / (daily_span + 1.0)
    return 1.0 - (1.0 - daily_alpha) ** sessions_per_week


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
    """Causal expanding FDM using only earlier weekly pooled observations.

    ``smoothing_span`` is the author's 125-business-day smoothing span. Since
    raw FDM is sampled weekly here, its decay is converted to the equivalent
    five-business-day weekly step. This approximates daily-space smoothing;
    exchange-holiday gaps are not represented exactly in this weekly helper.
    The first min_periods observations are warm-up.
    """
    if set(rule_names) != set(weights) or not rule_names:
        raise ValueError("rule names and forecast weights must match")
    weight_values = [float(weights[name]) for name in rule_names]
    if any(w < 0 or not math.isfinite(w) for w in weight_values) or not math.isclose(sum(weight_values), 1.0, abs_tol=1e-9):
        raise ValueError("forecast weights must be non-negative and sum to one")
    if min_periods < 2 or smoothing_span < 1:
        raise ValueError("min_periods must be >= 2 and smoothing_span must be positive")
    alpha = _weekly_alpha_from_daily_span(smoothing_span)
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

def build_pooled_weekly_fdm(
    instrument_forecasts: list[dict],
    rule_names: list[str],
    weights: dict[str, float],
    *,
    min_periods: int = 20,
    maximum: float = 2.5,
    smoothing_span: int = 125,
) -> dict[str, list[dict]]:
    """Pool the last available forecast per ISO week across instruments.

    Every instrument's forecast for a given week uses one shared FDM estimated
    only from pooled instrument-week rows strictly earlier than that week.
    ``smoothing_span`` is in business days (author software default: 125),
    converted to an equivalent five-session weekly EWMA step. This is a
    weekly approximation to the author's daily-space smoothing convention.
    This is deliberately separate from position generation.
    """
    from datetime import date

    if not instrument_forecasts:
        raise ValueError("instrument forecast histories are required")
    weekly: dict[tuple[int, int], list[dict]] = {}
    seen_secids = set()
    for instrument in instrument_forecasts:
        secid = str(instrument.get("secid") or "")
        if not secid or secid in seen_secids:
            raise ValueError("instrument SECIDs must be non-empty and unique")
        seen_secids.add(secid)
        latest_by_week = {}
        for row in instrument.get("history", []):
            day = date.fromisoformat(str(row["date"])[:10])
            values = row.get("rule_forecasts") or {}
            if any(name not in values or values[name] is None for name in rule_names):
                continue
            forecasts = {name: float(values[name]) for name in rule_names}
            if any(not math.isfinite(v) or abs(v) > 20.0 for v in forecasts.values()):
                raise ValueError("pooled component forecasts must be finite and capped at +/-20")
            week = day.isocalendar()[:2]
            latest_by_week[week] = {"secid": secid, "date": day.isoformat(), **forecasts}
        for week, row in latest_by_week.items():
            weekly.setdefault(week, []).append(row)

    weight_values = [float(weights[name]) for name in rule_names]
    if set(rule_names) != set(weights) or not rule_names:
        raise ValueError("rule names and forecast weights must match")
    if any(not math.isfinite(w) or w < 0 for w in weight_values) or not math.isclose(sum(weight_values), 1.0, abs_tol=1e-9):
        raise ValueError("forecast weights must be non-negative and sum to one")
    if min_periods < 2 or smoothing_span < 1:
        raise ValueError("min_periods must be >= 2 and smoothing_span must be positive")

    alpha = _weekly_alpha_from_daily_span(smoothing_span)
    smoothed = 1.0
    pooled_history: list[dict[str, float]] = []
    output = {secid: [] for secid in sorted(seen_secids)}
    for week in sorted(weekly):
        current_rows = sorted(weekly[week], key=lambda row: row["secid"])
        warmup = len(pooled_history) < min_periods
        raw_fdm = 1.0
        if not warmup:
            correlation = forecast_correlation_matrix(pooled_history, rule_names, floor_at_zero=True)
            raw_fdm = forecast_diversification_multiplier(correlation, weight_values, maximum=maximum)
            smoothed = alpha * raw_fdm + (1.0 - alpha) * smoothed
        fdm = 1.0 if warmup else smoothed
        for row in current_rows:
            forecasts = {name: row[name] for name in rule_names}
            combined = combine_forecasts(forecasts, weights, fdm)
            output[row["secid"]].append({
                "week": f"{week[0]}-W{week[1]:02d}",
                "date": row["date"],
                "fdm": round(fdm, 8),
                "raw_fdm": round(raw_fdm, 8),
                "pooled_prior_observations": len(pooled_history),
                "warmup": warmup,
                "combined_forecast": round(combined, 8),
            })
        pooled_history.extend({name: row[name] for name in rule_names} for row in current_rows)
    return output

