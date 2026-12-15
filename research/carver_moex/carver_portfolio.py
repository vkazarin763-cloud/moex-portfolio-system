"""Pure, fail-closed calculations for Carver-style portfolio sizing.

This module deliberately does not choose weights, correlations, capital or a
risk target. Those are research inputs and must be supplied explicitly.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


BUSINESS_DAYS_PER_YEAR = 256
AVERAGE_ABS_FORECAST = 10.0
FORECAST_CAP = 20.0
DIVERSIFICATION_MULTIPLIER_CAP = 2.5


def _positive(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return value


def annual_cash_vol_target(notional_capital: float, annual_vol_target_pct: float) -> float:
    capital = _positive("notional_capital", notional_capital)
    target = _positive("annual_vol_target_pct", annual_vol_target_pct)
    if target > 100:
        raise ValueError("annual_vol_target_pct must not exceed 100")
    return capital * target / 100.0


def daily_cash_vol_target(
    notional_capital: float,
    annual_vol_target_pct: float,
    business_days_per_year: int = BUSINESS_DAYS_PER_YEAR,
) -> float:
    if isinstance(business_days_per_year, bool) or business_days_per_year <= 0:
        raise ValueError("business_days_per_year must be a positive integer")
    return annual_cash_vol_target(notional_capital, annual_vol_target_pct) / business_days_per_year


def instrument_value_vol_from_point_vol(
    daily_price_point_vol: float,
    rub_per_price_point_per_contract: float,
    fx_to_account_currency: float = 1.0,
) -> float:
    """Daily one-contract value volatility in account currency."""
    return (
        _positive("daily_price_point_vol", daily_price_point_vol)
        * _positive("rub_per_price_point_per_contract", rub_per_price_point_per_contract)
        * _positive("fx_to_account_currency", fx_to_account_currency)
    )


def average_position_at_subsystem_level(
    daily_cash_vol_target_rub: float,
    instrument_daily_value_vol_rub: float,
) -> float:
    """Contracts for a combined forecast of +10, before portfolio weights."""
    return (
        _positive("daily_cash_vol_target_rub", daily_cash_vol_target_rub)
        / _positive("instrument_daily_value_vol_rub", instrument_daily_value_vol_rub)
    )


def subsystem_position(
    average_position: float,
    combined_forecast: float,
    average_abs_forecast: float = AVERAGE_ABS_FORECAST,
) -> float:
    avg_pos = _positive("average_position", average_position)
    avg_forecast = _positive("average_abs_forecast", average_abs_forecast)
    forecast = float(combined_forecast)
    if not math.isfinite(forecast) or abs(forecast) > FORECAST_CAP:
        raise ValueError("combined_forecast must be finite and within +/-20")
    return avg_pos * forecast / avg_forecast


def weighted_combined_forecast(
    forecasts: Mapping[str, float],
    weights: Mapping[str, float],
    *,
    diversification_multiplier: float = 1.0,
    cap: float = FORECAST_CAP,
) -> float:
    """Weighted rule forecasts × FDM, capped at +/-20; no implicit equal weights."""
    if not forecasts or set(forecasts) != set(weights):
        raise ValueError("forecast and weight keys must match and be non-empty")
    vals = {key: float(value) for key, value in forecasts.items()}
    wts = {key: float(value) for key, value in weights.items()}
    if any(not math.isfinite(v) for v in vals.values()):
        raise ValueError("forecasts must be finite")
    if any(not math.isfinite(w) or w < 0 for w in wts.values()):
        raise ValueError("forecast weights must be finite and non-negative")
    if not math.isclose(sum(wts.values()), 1.0, rel_tol=0, abs_tol=1e-8):
        raise ValueError("forecast weights must sum to 1")
    fdm = _positive("diversification_multiplier", diversification_multiplier)
    cap = _positive("cap", cap)
    return max(-cap, min(cap, sum(vals[k] * wts[k] for k in vals) * fdm))


def diversification_multiplier(
    weights: Sequence[float],
    correlation_matrix: Sequence[Sequence[float]],
    *,
    maximum: float = DIVERSIFICATION_MULTIPLIER_CAP,
) -> float:
    """DM = min(1 / sqrt(w.T @ C @ w), maximum)."""
    w = [float(value) for value in weights]
    matrix = [[float(value) for value in row] for row in correlation_matrix]
    n = len(w)
    if n == 0 or len(matrix) != n or any(len(row) != n for row in matrix):
        raise ValueError("correlation matrix dimensions must match non-empty weights")
    if any(not math.isfinite(value) or value < 0 for value in w):
        raise ValueError("weights must be finite and non-negative")
    if not math.isclose(sum(w), 1.0, rel_tol=0, abs_tol=1e-8):
        raise ValueError("instrument weights must sum to 1")
    for i in range(n):
        if not math.isclose(matrix[i][i], 1.0, abs_tol=1e-8):
            raise ValueError("correlation matrix diagonal must equal 1")
        for j in range(n):
            if not math.isfinite(matrix[i][j]) or not -1 <= matrix[i][j] <= 1:
                raise ValueError("correlations must be finite and within [-1, 1]")
            if not math.isclose(matrix[i][j], matrix[j][i], abs_tol=1e-8):
                raise ValueError("correlation matrix must be symmetric")
    max_dm = _positive("maximum", maximum)
    variance = sum(w[i] * matrix[i][j] * w[j] for i in range(n) for j in range(n))
    if variance <= 1e-14:
        raise ValueError("weighted portfolio correlation variance must be positive")
    return min(1.0 / math.sqrt(variance), max_dm)


def portfolio_position(
    subsystem_contracts: float,
    instrument_weight: float,
    instrument_diversification_multiplier: float,
) -> float:
    position = float(subsystem_contracts)
    weight = float(instrument_weight)
    idm = _positive("instrument_diversification_multiplier", instrument_diversification_multiplier)
    if not math.isfinite(position):
        raise ValueError("subsystem_contracts must be finite")
    if not math.isfinite(weight) or not 0 <= weight <= 1:
        raise ValueError("instrument_weight must be between 0 and 1")
    return position * weight * idm
