"""Carver-style, one-RUB-daily-risk subsystem return diagnostics.

This module is research-only. It uses the author's documented 35-day robust
EWMA percentage-volatility defaults for position scaling, causal lagged
forecasts, MOEX contract point values and official funding. Positions are
fractional risk-normalised units, not executable contract quantities.
"""
from __future__ import annotations

import math
from statistics import mean, stdev

from research.carver_moex.carver_instrument_correlation import build_instrument_correlation_history

VOL_DAYS = 35
VOL_MIN_PERIODS = 10
VOL_FLOOR_QUANTILE = 0.05
VOL_FLOOR_DAYS = 500
VOL_FLOOR_MIN_PERIODS = 100
VOL_ABS_MIN = 1e-10
ANNUALIZATION_DAYS = 252
FINAM_FUTURES_SELL_RATE = 0.0008


def _ewma_std_adjusted(values: list[float], span: int, min_periods: int) -> list[float | None]:
    """Pandas-compatible adjust=True, unbiased EWMA standard deviation."""
    if span <= 0 or min_periods <= 0:
        raise ValueError("span and min_periods must be positive")
    alpha = 2.0 / (span + 1.0)
    decay = 1.0 - alpha
    sum_w = sum_w2 = sum_wx = sum_wx2 = 0.0
    count = 0
    output: list[float | None] = []
    for value in values:
        sum_w = 1.0 + decay * sum_w
        sum_w2 = 1.0 + decay * decay * sum_w2
        sum_wx = value + decay * sum_wx
        sum_wx2 = value * value + decay * sum_wx2
        count += 1
        correction = 1.0 - sum_w2 / (sum_w * sum_w)
        if count < min_periods or correction <= 0.0:
            output.append(None)
            continue
        avg = sum_wx / sum_w
        variance = (sum_wx2 / sum_w - avg * avg) / correction
        output.append(math.sqrt(max(variance, 0.0)))
    return output


def _linear_quantile(values: list[float], quantile: float) -> float:
    if not values:
        raise ValueError("quantile requires observations")
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def robust_percentage_volatility(
    closes: list[float],
    *,
    days: int = VOL_DAYS,
    min_periods: int = VOL_MIN_PERIODS,
    floor_quantile: float = VOL_FLOOR_QUANTILE,
    floor_days: int = VOL_FLOOR_DAYS,
    floor_min_periods: int = VOL_FLOOR_MIN_PERIODS,
) -> list[float | None]:
    """Carver robust EWMA vol on percentage returns, in percentage points."""
    if len(closes) < 2 or any(not math.isfinite(float(x)) or float(x) <= 0 for x in closes):
        raise ValueError("at least two finite positive closes are required")
    if not 0.0 < floor_quantile < 1.0 or floor_days <= 0 or floor_min_periods <= 0:
        raise ValueError("invalid volatility floor parameters")
    returns_pct = [
        100.0 * (float(closes[i]) / float(closes[i - 1]) - 1.0)
        for i in range(1, len(closes))
    ]
    raw = [None] + _ewma_std_adjusted(returns_pct, days, min_periods)
    floored: list[float | None] = []
    for i, value in enumerate(raw):
        window = [x for x in raw[max(0, i - floor_days + 1):i + 1] if x is not None]
        floor = _linear_quantile(window, floor_quantile) if len(window) >= floor_min_periods else 0.0
        if value is None:
            floored.append(None)
        else:
            floored.append(max(value, VOL_ABS_MIN, floor))
    return floored


def _pearson(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 2:
        return None
    lm, rm = mean(left), mean(right)
    ldev = [x - lm for x in left]
    rdev = [x - rm for x in right]
    denom = math.sqrt(sum(x * x for x in ldev) * sum(x * x for x in rdev))
    if denom <= 0:
        return None
    return sum(x * y for x, y in zip(ldev, rdev)) / denom


def _effective_fdm_by_date(report: dict, day: str) -> float:
    """Use only the last weekly FDM published strictly before this date."""
    eligible = [
        row for row in report.get("weekly_pooled_fdm", [])
        if str(row.get("date", "")) < day
    ]
    return float(eligible[-1]["fdm"]) if eligible else 1.0


def _forecast_by_date(report: dict) -> dict[str, float]:
    result = {}
    for row in report.get("history", []):
        raw = row.get("combined_forecast")
        if raw is not None:
            result[str(row["date"])[:10]] = float(raw)
    return result


def build_instrument_subsystem_returns(
    secid: str,
    bars: list[dict],
    market_security: dict,
    funding_by_date: dict[str, float],
    forecast_report: dict,
    *,
    funding_start: str,
    cost_ticks_per_side: float = 1.0,
    forecast_lag_sessions: int = 1,
) -> dict:
    """Build causal daily P/L for a one-RUB daily cash-volatility target."""
    if forecast_lag_sessions < 1:
        raise ValueError("forecast_lag_sessions must be at least one")
    point_value = float(market_security["STEPPRICE"]) / float(market_security["MINSTEP"])
    tick_value = float(market_security["STEPPRICE"])
    lot_volume = float(market_security["LOTVOLUME"])
    if min(point_value, tick_value, lot_volume) <= 0:
        raise ValueError(f"{secid}: invalid contract value metadata")
    dates = [str(row["begin"])[:10] for row in bars]
    closes = [float(row["close"]) for row in bars]
    if dates != sorted(dates) or len(set(dates)) != len(dates):
        raise ValueError(f"{secid}: bars must have unique ascending dates")
    if len(funding_by_date) == 0:
        raise ValueError(f"{secid}: official funding history is required")
    forecast = _forecast_by_date(forecast_report)
    vol_pct = robust_percentage_volatility(closes)
    rows = []
    previous_position = 0.0
    for i, day in enumerate(dates):
        if day <= funding_start or i == 0:
            continue
        previous_day = dates[i - 1]
        signal_index = i - forecast_lag_sessions
        if signal_index < 0:
            continue
        signal_day = dates[signal_index]
        previous_vol = vol_pct[i - 1]
        previous_forecast = forecast.get(signal_day)
        if previous_vol is None or previous_vol <= 0 or previous_forecast is None:
            continue
        previous_price = closes[i - 1]
        # pysystemtrade: block value = price * point value * 1%; multiply
        # by daily percentage volatility (expressed in percent, not fraction).
        instrument_cash_vol_per_contract = previous_price * point_value * 0.01 * previous_vol
        if not math.isfinite(instrument_cash_vol_per_contract) or instrument_cash_vol_per_contract <= 0:
            raise ValueError(f"{secid}: invalid daily instrument cash volatility on {previous_day}")
        average_subsystem_position = 1.0 / instrument_cash_vol_per_contract
        fdm = _effective_fdm_by_date(forecast_report, day)
        combined_forecast = max(-20.0, min(20.0, previous_forecast * fdm))
        position = average_subsystem_position * combined_forecast / 10.0
        price_pnl = position * (closes[i] - previous_price) * point_value
        if day not in funding_by_date:
            from datetime import date
            if date.fromisoformat(day).weekday() < 5:
                raise ValueError(f"{secid}: missing official funding on settlement weekday {day}")
            funding_cashflow = 0.0
        else:
            funding_cashflow = -position * float(funding_by_date[day]) * lot_volume
        turnover = abs(position - previous_position)
        tick_cost = turnover * cost_ticks_per_side * tick_value
        sell_units = max(previous_position - position, 0.0)
        sell_fee = sell_units * closes[i] * lot_volume * FINAM_FUTURES_SELL_RATE
        gross_plus_funding = price_pnl + funding_cashflow
        net = gross_plus_funding - tick_cost - sell_fee
        rows.append({
            "date": day,
            "position_risk_units": position,
            "combined_forecast": combined_forecast,
            "fdm_lagged": fdm,
            "price_pnl_rub_per_1rub_daily_target": price_pnl,
            "funding_pnl_rub_per_1rub_daily_target": funding_cashflow,
            "gross_plus_funding_rub_per_1rub_daily_target": gross_plus_funding,
            "tick_cost_rub_per_1rub_daily_target": tick_cost,
            "finam_sell_fee_rub_per_1rub_daily_target": sell_fee,
            "net_pnl_rub_per_1rub_daily_target": net,
        })
        previous_position = position

    # Charge the final liquidation at the final close, consistent with the
    # existing one-contract audit. Fractional risk units remain diagnostic.
    if rows:
        last = rows[-1]
        final_position = float(last["position_risk_units"])
        final_tick = abs(final_position) * cost_ticks_per_side * tick_value
        final_sell_fee = max(final_position, 0.0) * closes[-1] * lot_volume * FINAM_FUTURES_SELL_RATE
        last["tick_cost_rub_per_1rub_daily_target"] += final_tick
        last["finam_sell_fee_rub_per_1rub_daily_target"] += final_sell_fee
        last["net_pnl_rub_per_1rub_daily_target"] -= final_tick + final_sell_fee

    net_values = [row["net_pnl_rub_per_1rub_daily_target"] for row in rows]
    gross_values = [row["gross_plus_funding_rub_per_1rub_daily_target"] for row in rows]
    net_std = stdev(net_values) if len(net_values) > 1 else 0.0
    return {
        "secid": secid,
        "method": f"Carver subsystem volatility scaling, normalized to 1 RUB daily cash-volatility target; forecast lagged {forecast_lag_sessions} sessions; FDM lagged to prior weekly observation.",
        "forecast_lag_sessions": forecast_lag_sessions,
        "sample": {"from": rows[0]["date"] if rows else None, "to": rows[-1]["date"] if rows else None, "observations": len(rows)},
        "cost_ticks_per_side": cost_ticks_per_side,
        "volatility": {
            "method": "pysystemtrade robust_vol_calc on daily percentage returns",
            "days": VOL_DAYS, "min_periods": VOL_MIN_PERIODS,
            "floor_quantile": VOL_FLOOR_QUANTILE, "floor_days": VOL_FLOOR_DAYS,
            "floor_min_periods": VOL_FLOOR_MIN_PERIODS,
        },
        "daily_net_pnl_mean_rub_per_1rub_daily_target": mean(net_values) if net_values else None,
        "daily_net_pnl_stdev_rub_per_1rub_daily_target": net_std if rows else None,
        "annualized_net_pnl_stdev_rub_per_1rub_daily_target": net_std * math.sqrt(ANNUALIZATION_DAYS) if rows else None,
        "gross_plus_funding_total_rub_per_1rub_daily_target": round(sum(gross_values), 8),
        "net_total_rub_per_1rub_daily_target": round(sum(net_values), 8),
        "history": rows,
        "positions_are_executable_contracts": False,
    }


def correlation_matrix(
    series_by_instrument: dict[str, dict[str, float]],
    *,
    start_date: str | None = None,
    minimum_observations: int = 60,
) -> dict:
    instruments = sorted(series_by_instrument)
    matrix: dict[str, dict[str, float | None]] = {}
    counts: dict[str, dict[str, int]] = {}
    for left in instruments:
        matrix[left], counts[left] = {}, {}
        for right in instruments:
            common = sorted(set(series_by_instrument[left]) & set(series_by_instrument[right]))
            if start_date is not None:
                common = [day for day in common if day >= start_date]
            x = [series_by_instrument[left][day] for day in common]
            y = [series_by_instrument[right][day] for day in common]
            counts[left][right] = len(common)
            corr = _pearson(x, y) if len(common) >= minimum_observations else None
            matrix[left][right] = round(corr, 8) if corr is not None else None
    return {
        "method": "Pearson correlation of aligned daily subsystem P/L series; pairwise complete observations.",
        "minimum_observations": minimum_observations,
        "start_date": start_date,
        "correlations": matrix,
        "observation_counts": counts,
    }


def build_subsystem_correlation_audit(
    bars_by_instrument: dict[str, list[dict]],
    metadata: dict,
    funding_payloads: dict,
    forecast_reports: list[dict],
    instrument_summaries: list[dict],
    *,
    cost_ticks_per_side: float = 1.0,
) -> dict:
    """Build normalized subsystem return series and full/OOS correlation matrices."""
    reports = {row["secid"]: row for row in forecast_reports}
    summaries = {row["secid"]: row for row in instrument_summaries}
    outputs = {}
    for secid, bars in bars_by_instrument.items():
        funding_item = funding_payloads.get(secid)
        if funding_item is None:
            raise ValueError(f"{secid}: funding payload is required for subsystem audit")
        funding = {str(row["date"]): float(row["swap_rate"]) for row in funding_item["observations"]}
        market_rows = metadata.get(secid, {}).get("market_security", [])
        if len(market_rows) != 1:
            raise ValueError(f"{secid}: exact market security metadata is required")
        outputs[secid] = build_instrument_subsystem_returns(
            secid, bars, market_rows[0], funding, reports[secid],
            funding_start=min(funding), cost_ticks_per_side=cost_ticks_per_side,
        )

    def extract(field: str) -> dict[str, dict[str, float]]:
        result = {}
        for secid, report in outputs.items():
            result[secid] = {
                row["date"]: float(row[field]) for row in report["history"]
            }
        return result

    oos_start = max(str(row["out_of_sample_start"]) for row in instrument_summaries)
    net = extract("net_pnl_rub_per_1rub_daily_target")
    gross = extract("gross_plus_funding_rub_per_1rub_daily_target")
    instrument_corr_net = build_instrument_correlation_history(net)
    instrument_corr_gross = build_instrument_correlation_history(gross)
    return {
        "status": "research_diagnostic_only",
        "normalization": "Each instrument subsystem targets 1 RUB daily cash volatility at forecast +10 before instrument weights/IDM; fractional risk units are not executable contracts.",
        "forecast_combination_status": "PROVISIONAL_EQUAL_WEIGHTS_AND_POOLED_WEEKLY_FDM_NOT_VERIFIED_FINAL_BOOK_PARAMETERS",
        "position_sizing_status": "No capital, portfolio risk target, instrument weights, IDM allocation, or executable contract rounding applied.",
        "cost_model": {
            "ticks_per_execution_side": cost_ticks_per_side,
            "finam_sell_fee_rate": FINAM_FUTURES_SELL_RATE,
            "funding": "Official MOEX SWAPRATE × exact MOEX LOTVOLUME; long pays positive rate.",
        },
        "instruments": outputs,
        "correlations": {
            "full_net_after_costs": correlation_matrix(net),
            "full_gross_plus_funding_before_execution_costs": correlation_matrix(gross),
            "out_of_sample_net_after_costs": correlation_matrix(net, start_date=oos_start),
            "out_of_sample_gross_plus_funding_before_execution_costs": correlation_matrix(gross, start_date=oos_start),
            "carver_weekly_instrument_correlation_net": instrument_corr_net,
            "carver_weekly_instrument_correlation_gross_plus_funding": instrument_corr_gross,
        },
        "out_of_sample_common_start": oos_start,
        "limitations": [
            "The 35-day robust percentage-volatility estimator and its 5% rolling floor follow current public pysystemtrade defaults; the book excerpt itself has not been supplied.",
            "The six-rule equal-weight forecast combination and pooled weekly FDM remain provisional research conventions.",
            "One-RUB daily volatility is a unit normalization, not an account capital or portfolio volatility target.",
            "Fractional risk units are not executable contracts; no instrument weights, IDM, capital multiplier, buffering or contract rounding is applied.",
            "Funding and the user's 0.08% sell-fee assumption are included; tick costs are modeled proxies, not observed historical fills.",
            "Three instruments and this sample length may be inadequate for stable correlation estimation; matrices are diagnostics, not approved portfolio weights.",
            "No live orders or production integrations.",
        ],
    }
