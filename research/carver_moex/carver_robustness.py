"""Robustness diagnostics for EWMAC rule-weight and IDM sensitivities.

All alternative weights are explicitly labelled exploratory. This module does
not choose weights, optimize performance, create positions, or calculate P/L.
"""
from __future__ import annotations

import math
from datetime import date
from statistics import mean, median, stdev

from research.carver_moex.carver_forecast_combination import build_pooled_weekly_fdm
from research.carver_moex.carver_subsystem_returns import (
    build_instrument_subsystem_returns, correlation_matrix,
)

RULE_NAMES = [
    "ewmac_2_8", "ewmac_4_16", "ewmac_8_32",
    "ewmac_16_64", "ewmac_32_128", "ewmac_64_256",
]

RULE_WEIGHT_SCENARIOS = {
    "equal": {name: 1.0 / 6.0 for name in RULE_NAMES},
    "fast_tilt": dict(zip(RULE_NAMES, [0.30, 0.25, 0.18, 0.12, 0.09, 0.06])),
    "slow_tilt": dict(zip(RULE_NAMES, [0.06, 0.09, 0.12, 0.18, 0.25, 0.30])),
    "short_half_long_half": dict(zip(RULE_NAMES, [0.25, 0.25, 0.0, 0.0, 0.25, 0.25])),
}


def _corr(x: list[float], y: list[float]) -> float | None:
    if len(x) != len(y) or len(x) < 2:
        return None
    mx, my = mean(x), mean(y)
    dx, dy = [v - mx for v in x], [v - my for v in y]
    denom = math.sqrt(sum(v*v for v in dx) * sum(v*v for v in dy))
    return sum(a*b for a, b in zip(dx, dy)) / denom if denom else None


def build_rule_weight_sensitivity(forecast_reports: list[dict]) -> dict:
    if not forecast_reports:
        raise ValueError("forecast reports are required")
    scenario_histories = {}
    for label, weights in RULE_WEIGHT_SCENARIOS.items():
        pooled = build_pooled_weekly_fdm(
            forecast_reports, RULE_NAMES, weights, min_periods=20,
            maximum=2.5, smoothing_span=125,
        )
        scenario_histories[label] = pooled

    instruments = sorted(row["secid"] for row in forecast_reports)
    per_instrument = {}
    for secid in instruments:
        by_scenario = {}
        for label in RULE_WEIGHT_SCENARIOS:
            rows = scenario_histories[label].get(secid, [])
            by_scenario[label] = {row["date"]: row["combined_forecast"] for row in rows}
        common = sorted(set(by_scenario["equal"]))
        baseline = [by_scenario["equal"][day] for day in common]
        summaries = {}
        for label, series in by_scenario.items():
            dates = sorted(set(common) & set(series))
            values = [series[day] for day in dates]
            base = [by_scenario["equal"][day] for day in dates]
            annual = {}
            for year in sorted({day[:4] for day in dates}):
                selected = [series[day] for day in dates if day.startswith(year)]
                annual[year] = {
                    "weeks": len(selected),
                    "mean_abs_forecast": round(mean(abs(x) for x in selected), 6) if selected else None,
                    "mean_forecast": round(mean(selected), 6) if selected else None,
                }
            summaries[label] = {
                "weeks": len(values),
                "mean_abs_forecast": round(mean(abs(x) for x in values), 6) if values else None,
                "mean_forecast": round(mean(values), 6) if values else None,
                "correlation_vs_equal": round(_corr(values, base), 6) if label != "equal" and values else (1.0 if values else None),
                "direction_agreement_vs_equal_pct": round(100 * sum((a > 0) == (b > 0) for a,b in zip(values,base)) / len(values), 2) if values else None,
                "annual": annual,
                "latest_combined_forecast": values[-1] if values else None,
                "latest_fdm": scenario_histories[label][secid][-1]["fdm"] if scenario_histories[label].get(secid) else None,
            }
        per_instrument[secid] = summaries
    return {
        "status": "research_diagnostic_only",
        "rule_names": RULE_NAMES,
        "scenarios": RULE_WEIGHT_SCENARIOS,
        "instruments": per_instrument,
        "method": "Each scenario independently estimates causal pooled weekly FDM from prior instrument-week observations; weighted capped rule forecasts are combined and capped at +/-20.",
        "limitations": [
            "Alternative rule weights are diagnostic perturbations, not book-prescribed weights.",
            "No scenario is selected by profitability or optimized on the sample.",
            "This section compares forecast stability only; scenario-specific normalized subsystem P/L is calculated separately below.",
            "The weekly FDM smoothing span of 125 is the public author software convention, not a literal book constant.",
        ],
        "positions_generated": False,
        "weights_approved": False,
    }


def build_idm_segment_summary(idm_report: dict) -> dict:
    history = idm_report.get("history", [])
    if not history:
        return {"status": "insufficient_history", "segments": {}}
    segments = {}
    years = sorted({row["date"][:4] for row in history})
    for year in years:
        rows = [row for row in history if row["date"].startswith(year)]
        end = rows[-1]
        segments[year] = {}
        for label in idm_report["candidate_weights"]:
            values = [row["smoothed_idm"][label] for row in rows if label in row["smoothed_idm"]]
            segments[year][label] = {
                "observations": len(values),
                "mean": round(mean(values), 6) if values else None,
                "minimum": round(min(values), 6) if values else None,
                "maximum": round(max(values), 6) if values else None,
                "last": round(values[-1], 6) if values else None,
                "last_snapshot_date": end["correlation_snapshot_date"],
            }
    return {
        "status": "research_diagnostic_only",
        "segments_by_calendar_year": segments,
        "latest": idm_report.get("latest"),
        "weights_approved": False,
        "positions_generated": False,
    }


def _series_metrics(history: list[dict], field: str, *, start_date: str | None = None) -> dict:
    rows = [row for row in history if start_date is None or row["date"] >= start_date]
    values = [float(row[field]) for row in rows]
    if not values:
        return {"observations": 0, "total": None, "daily_mean": None, "daily_stdev": None, "annualized_stdev": None, "sharpe": None, "max_drawdown": None}
    daily_mean = mean(values)
    daily_stdev = stdev(values) if len(values) > 1 else 0.0
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return {
        "observations": len(values),
        "total": round(sum(values), 6),
        "daily_mean": round(daily_mean, 8),
        "daily_stdev": round(daily_stdev, 8),
        "annualized_stdev": round(daily_stdev * math.sqrt(252), 8),
        "sharpe": round(daily_mean / daily_stdev * math.sqrt(252), 6) if daily_stdev > 0 else None,
        "max_drawdown": round(max_dd, 6),
    }



def _six_month_segments(history: list[dict], field: str, *, oos_start: str) -> dict:
    """Summarize non-overlapping calendar half-years without carrying DD across segments."""
    dates = sorted({str(row["date"]) for row in history})
    if not dates:
        return {}
    first_year, last_year = int(dates[0][:4]), int(dates[-1][:4])
    result = {}
    for year in range(first_year, last_year + 1):
        for half, start, end in (
            ("H1", f"{year}-01-01", f"{year}-06-30"),
            ("H2", f"{year}-07-01", f"{year}-12-31"),
        ):
            rows = [row for row in history if start <= str(row["date"]) <= end]
            if not rows:
                continue
            result[f"{year}-{half}"] = {
                "from": rows[0]["date"],
                "to": rows[-1]["date"],
                "full": _series_metrics(rows, field),
                "out_of_sample": (
                    _series_metrics(rows, field, start_date=oos_start)
                    if rows[-1]["date"] >= oos_start else None
                ),
            }
    return result




def _rolling_window_diagnostics(history: list[dict], field: str, *, oos_start: str) -> dict:
    """Summarize trailing 3/6 calendar-month windows at monthly endpoints.

    Windows are intentionally sampled once per calendar month to avoid treating
    every overlapping daily endpoint as an independent observation. OOS windows
    must lie wholly after the common OOS start.
    """
    if not history:
        return {"method": "monthly_endpoints_calendar_windows", "windows": {}}
    ordered = sorted(history, key=lambda row: str(row["date"]))
    by_month = {}
    for row in ordered:
        day = str(row["date"])
        by_month[day[:7]] = row
    first_month = str(ordered[0]["date"])[:7]
    results = {}
    for months in (3, 6):
        windows = []
        for end_month, end_row in sorted(by_month.items()):
            end_day = date.fromisoformat(str(end_row["date"]))
            start_ordinal = end_day.year * 12 + end_day.month - months
            start_year, start_month0 = divmod(start_ordinal, 12)
            start_month = start_month0 + 1
            start_label = f"{start_year:04d}-{start_month:02d}"
            if start_label < first_month:
                continue
            start_day = f"{start_label}-01"
            rows = [
                row for row in ordered
                if start_day <= str(row["date"]) <= str(end_row["date"])
            ]
            if not rows or str(rows[0]["date"])[:7] != start_label:
                continue
            windows.append({
                "from": rows[0]["date"],
                "to": end_row["date"],
                "metrics": _series_metrics(rows, field),
            })
        oos_windows = [
            row for row in windows if row["from"] >= oos_start
        ]
        def summarize(items):
            totals = [item["metrics"]["total"] for item in items
                      if item["metrics"]["total"] is not None]
            drawdowns = [item["metrics"]["max_drawdown"] for item in items
                         if item["metrics"]["max_drawdown"] is not None]
            worst = min(items, key=lambda item: item["metrics"]["total"]) if totals else None
            return {
                "window_count": len(totals),
                "profitable_windows": sum(value > 0 for value in totals),
                "profitable_windows_pct": round(
                    100 * sum(value > 0 for value in totals) / len(totals), 2
                ) if totals else None,
                "median_window_total": round(median(totals), 6) if totals else None,
                "worst_window_total": round(min(totals), 6) if totals else None,
                "best_window_total": round(max(totals), 6) if totals else None,
                "worst_window_max_drawdown": round(max(drawdowns), 6) if drawdowns else None,
                "worst_window": (
                    {"from": worst["from"], "to": worst["to"]}
                    if worst else None
                ),
            }
        results[f"{months}m"] = {
            "all_history": summarize(windows),
            "out_of_sample": summarize(oos_windows),
            "windows": windows,
            "out_of_sample_windows": oos_windows,
        }
    return {
        "method": "Monthly endpoint; trailing calendar months; OOS windows are wholly after the common OOS start. Overlapping windows are descriptive and not independent samples.",
        "windows": results,
    }


def build_research_readiness(
    market_payload: dict | None,
    funding_payloads: dict | None,
) -> dict:
    """Audit official funding coverage and disclose non-modeled execution costs.

    This is a research-quality gate only. It never authorizes or sizes trades.
    Candle dates before the first official funding observation are retained for
    indicator warmup and are not treated as missing funding.
    """
    if market_payload is None or funding_payloads is None:
        return {
            "status": "not_evaluated",
            "funding_coverage": {},
            "historical_execution_costs_complete": False,
            "untouched_holdout_available": False,
            "trading_authorized": False,
            "positions_generated": False,
        }

    coverage = {}
    for secid, item in sorted(funding_payloads.items()):
        observations = item.get("observations", [])
        funding_dates = [str(row.get("date", ""))[:10] for row in observations]
        valid_dates = [day for day in funding_dates if len(day) == 10]
        unique_funding_dates = set(valid_dates)
        bar_rows = market_payload.get("daily_bars", {}).get(secid, [])
        bar_dates = {
            str(row.get("begin", row.get("date", "")))[:10]
            for row in bar_rows
            if row.get("begin", row.get("date"))
        }
        first_funding = min(unique_funding_dates) if unique_funding_dates else None
        last_funding = max(unique_funding_dates) if unique_funding_dates else None
        dates_inside_funding_window = {
            day for day in bar_dates
            if first_funding is not None and last_funding is not None
            and first_funding <= day <= last_funding
        }
        # MOEX perpetual daily candles may include weekend-marked bars, while
        # official SWAPRATE settlement observations are not published on
        # non-settlement weekend dates. Do not classify those as missing.
        weekend_candle_dates = sorted(
            day for day in dates_inside_funding_window
            if date.fromisoformat(day).weekday() >= 5
        )
        expected_dates = {
            day for day in dates_inside_funding_window
            if date.fromisoformat(day).weekday() < 5
        }
        missing_dates = sorted(expected_dates - unique_funding_dates)
        duplicate_count = len(valid_dates) - len(unique_funding_dates)
        null_rate_dates = [
            str(row.get("date", ""))[:10]
            for row in observations
            if row.get("swap_rate") is None
        ]
        coverage[secid] = {
            "first_funding_date": first_funding,
            "last_funding_date": last_funding,
            "funding_observations": len(observations),
            "unique_funding_dates": len(unique_funding_dates),
            "expected_weekday_candle_dates_within_funding_window": len(expected_dates),
            "weekend_candle_dates_excluded_as_non_settlement": weekend_candle_dates,
            "missing_funding_dates": missing_dates,
            "duplicate_funding_date_count": duplicate_count,
            "null_swap_rate_dates": null_rate_dates,
            "coverage_pct": (
                round(100.0 * (len(expected_dates) - len(missing_dates)) / len(expected_dates), 4)
                if expected_dates else None
            ),
            "status": (
                "pass" if expected_dates and not missing_dates and not duplicate_count
                and not null_rate_dates else "attention"
            ),
        }

    coverage_pass = bool(coverage) and all(
        row["status"] == "pass" for row in coverage.values()
    )
    return {
        "status": "research_only",
        "funding_coverage": coverage,
        "official_funding_coverage_pass": coverage_pass,
        "historical_execution_costs_complete": False,
        "execution_cost_gaps": [
            "Historical bid/ask spread and actual fill slippage are not available in the backtest.",
            "MOEX exchange and clearing fees are not included in the historical P/L.",
            "Taxes, financing, margin funding and market impact are not included.",
            "The one-tick-per-side model is a stress proxy, not an observed fill series.",
        ],
        "untouched_holdout_available": False,
        "historical_sample_was_inspected_during_development": True,
        "trading_authorized": False,
        "positions_generated": False,
        "interpretation": (
            "Passing funding coverage validates only the alignment of official SWAPRATE "
            "observations to candle dates inside the available funding window. It does not "
            "validate fills, full costs, profitability, capital sizing or live readiness."
        ),
    }


def build_portfolio_weight_idm_sensitivity(
    subsystem_report: dict,
    idm_reports: dict[str, dict],
) -> dict:
    """Aggregate normalized subsystem P/L under explicit candidate weights and causal IDM."""
    if subsystem_report.get("status") != "research_diagnostic_only":
        raise ValueError("diagnostic subsystem report is required")
    net_key = "carver_weekly_instrument_correlation_net"
    if net_key not in idm_reports:
        raise ValueError("net instrument-correlation IDM report is required")
    idm_history = idm_reports[net_key].get("history", [])
    scenarios = subsystem_report.get("scenarios", {})
    if not idm_history or not scenarios:
        raise ValueError("subsystem scenarios and IDM history are required")
    candidate_weights = {
        "50/25/25": {"IMOEXF": 0.50, "CNYRUBF": 0.25, "USDRUBF": 0.25},
        "33.3/33.3/33.3": {"IMOEXF": 1.0/3.0, "CNYRUBF": 1.0/3.0, "USDRUBF": 1.0/3.0},
        "40/30/30": {"IMOEXF": 0.40, "CNYRUBF": 0.30, "USDRUBF": 0.30},
        "60/20/20": {"IMOEXF": 0.60, "CNYRUBF": 0.20, "USDRUBF": 0.20},
        "25/37.5/37.5": {"IMOEXF": 0.25, "CNYRUBF": 0.375, "USDRUBF": 0.375},
    }
    idm_by_date = {row["date"]: row["smoothed_idm"] for row in idm_history}
    dates = sorted(set.intersection(*[
        set(row["date"] for row in scenario["instruments"][secid]["_daily"])
        for scenario in []
    ])) if False else None
    # The source report intentionally stores summaries, not raw histories. Rebuild
    # daily series from the scenario P/L rows attached by the caller when present.
    result = {}
    for rule_label, scenario in scenarios.items():
        instruments = scenario["instruments"]
        daily = {}
        for secid, item in instruments.items():
            rows = item.get("daily_history")
            if rows is None:
                raise ValueError("daily_history is required for portfolio aggregation")
            daily[secid] = {row["date"]: float(row["net_pnl_rub_per_1rub_daily_target"]) for row in rows}
        common_dates = sorted(set.intersection(*(set(values) for values in daily.values())))
        portfolios = {}
        for weight_label, weights in candidate_weights.items():
            series = []
            for day in common_dates:
                if day not in idm_by_date:
                    continue
                multiplier = float(idm_by_date[day][weight_label])
                pnl = sum(weights[secid] * multiplier * daily[secid][day] for secid in weights)
                series.append({"date": day, "pnl": pnl})
            history = [{"date": row["date"], "value": row["pnl"]} for row in series]
            portfolios[weight_label] = {
                "weights": weights,
                "latest_idm": idm_by_date[series[-1]["date"]][weight_label] if series else None,
                "full": _series_metrics(history, "value"),
                "out_of_sample": _series_metrics(history, "value", start_date=subsystem_report["out_of_sample_common_start"]),
                "six_month_segments": _six_month_segments(
                    history, "value", oos_start=subsystem_report["out_of_sample_common_start"]
                ),
                "positions_generated": False,
            }
        result[rule_label] = portfolios
    return {
        "status": "research_diagnostic_only",
        "method": "Sum of per-instrument 1-RUB-daily-target normalized subsystem P/L multiplied by explicit candidate instrument weights and causal net-correlation IDM. No account capital or portfolio risk target is applied.",
        "rule_weight_scenarios": result,
        "candidate_weights_are_approved": False,
        "positions_generated": False,
        "capital_or_portfolio_risk_sizing_performed": False,
        "limitations": [
            "Candidate instrument weights are sensitivity cases, not book-mandated or approved weights.",
            "IDM is estimated from the equal-rule-weight subsystem correlation history and then applied unchanged across EWMAC rule-weight sensitivity cases.",
            "The normalized aggregation is not a real account return, contract P/L, or proof of investable profitability.",
        ],
    }


def _market_regime_labels(bars: list[dict]) -> dict[str, str]:
    """Assign each session a regime using prices available before that session.

    High volatility has precedence when 20-session realized volatility exceeds
    the median of the prior up-to-252 available 20-session volatility readings
    (at least 60 prior readings). Otherwise, classify as trend when the
    63-session absolute cumulative log return divided by its realized
    volatility exceeds 1.0; classify remaining observations as range.
    This is an exploratory, predeclared diagnostic, not a Carver book rule.
    """
    ordered = sorted(
        (row for row in bars if row.get("close") is not None),
        key=lambda row: str(row["begin"]),
    )
    dates = [str(row["begin"])[:10] for row in ordered]
    closes = [float(row["close"]) for row in ordered]
    returns = [None] + [
        math.log(closes[i] / closes[i - 1]) if closes[i] > 0 and closes[i - 1] > 0 else None
        for i in range(1, len(closes))
    ]
    vol20 = [None] * len(closes)
    for i in range(20, len(closes)):
        window = returns[i - 19:i + 1]
        if all(value is not None for value in window):
            vol20[i] = math.sqrt(sum(value * value for value in window))
    labels = {}
    prior_vol_readings = []
    for i, day in enumerate(dates):
        prior_index = i - 1
        if prior_index < 63:
            continue
        recent_vol = vol20[prior_index]
        history_vol = prior_vol_readings[-252:]
        if recent_vol is not None and len(history_vol) >= 60 and recent_vol > median(history_vol):
            labels[day] = "high_volatility"
        else:
            window = returns[prior_index - 62:prior_index + 1]
            if len(window) == 63 and all(value is not None for value in window):
                directional = abs(sum(window))
                realized = math.sqrt(sum(value * value for value in window))
                labels[day] = "trend" if realized > 0 and directional / realized >= 1.0 else "range"
        if recent_vol is not None:
            prior_vol_readings.append(recent_vol)
    return labels


def _market_regime_pnl_summary(history: list[dict], regime_by_date: dict[str, str],
                               field: str, *, start_date: str | None = None) -> dict:
    def summarize(rows_by_regime: dict[str, list[dict]]) -> dict:
        total_count = sum(len(items) for items in rows_by_regime.values())
        return {
            label: {
                **_series_metrics(rows, "value"),
                "share_of_observations_pct": round(100 * len(rows) / total_count, 2) if total_count else None,
            }
            for label, rows in rows_by_regime.items()
        }

    grouped = {"trend": [], "range": [], "high_volatility": [], "unclassified": []}
    yearly = {}
    for row in history:
        day = str(row["date"])
        if start_date is not None and day < start_date:
            continue
        regime = regime_by_date.get(day, "unclassified")
        item = {"date": day, "value": float(row[field])}
        grouped[regime].append(item)
        yearly.setdefault(day[:4], {key: [] for key in grouped})[regime].append(item)
    return {
        **summarize(grouped),
        "by_calendar_year": {year: summarize(rows) for year, rows in sorted(yearly.items())},
    }


def build_rule_weight_subsystem_pnl_sensitivity(
    market_payload: dict,
    funding_payloads: dict[str, dict],
    instrument_summaries: list[dict],
    forecast_reports: list[dict],
    *,
    cost_ticks_per_side: float = 1.0,
    forecast_lag_sessions: int = 1,
) -> dict:
    """Recalculate normalized subsystem P/L for each explicit rule-weight case."""
    if forecast_lag_sessions < 1:
        raise ValueError("forecast_lag_sessions must be at least one")
    bars_by_instrument = market_payload.get("daily_bars", {})
    metadata = market_payload.get("metadata", {})
    reports = {row["secid"]: row for row in forecast_reports}
    summaries = {row["secid"]: row for row in instrument_summaries}
    secids = sorted(bars_by_instrument)
    if set(secids) != set(reports) or set(secids) != set(funding_payloads) or set(secids) != set(summaries):
        raise ValueError("market bars, forecasts, funding and summaries must cover identical instruments")
    oos_start = max(str(summaries[secid]["out_of_sample_start"]) for secid in secids)
    scenario_results = {}
    for label, weights in RULE_WEIGHT_SCENARIOS.items():
        pooled = build_pooled_weekly_fdm(
            forecast_reports, RULE_NAMES, weights, min_periods=20,
            maximum=2.5, smoothing_span=125,
        )
        per_instrument = {}
        net_series, gross_series = {}, {}
        for secid in secids:
            source = reports[secid]
            daily_history = []
            for row in source["history"]:
                values = row.get("rule_forecasts") or {}
                if any(values.get(name) is None for name in RULE_NAMES):
                    combined = None
                else:
                    combined = sum(float(values[name]) * weights[name] for name in RULE_NAMES)
                    combined = max(-20.0, min(20.0, combined))
                daily_history.append({"date": row["date"], "combined_forecast": combined})
            forecast_report = {
                "history": daily_history,
                "weekly_pooled_fdm": pooled.get(secid, []),
            }
            funding_item = funding_payloads[secid]
            funding = {
                str(row["date"]): float(row["swap_rate"])
                for row in funding_item["observations"]
            }
            market_rows = metadata.get(secid, {}).get("market_security", [])
            if len(market_rows) != 1:
                raise ValueError(f"{secid}: exact market security metadata is required")
            # Match the backtest's verified funded endpoint. The public ISS
            # candle feed can expose an in-progress latest session without a
            # corresponding settlement funding record.
            funded_end = str(summaries[secid]["period"]["to"])
            funded_bars = [
                row for row in bars_by_instrument[secid]
                if str(row["begin"])[:10] <= funded_end
            ]
            if not funded_bars:
                raise ValueError(f"{secid}: no bars remain after funded-end alignment")
            subsystem = build_instrument_subsystem_returns(
                secid, funded_bars, market_rows[0], funding,
                forecast_report, funding_start=min(funding),
                cost_ticks_per_side=cost_ticks_per_side,
                forecast_lag_sessions=forecast_lag_sessions,
            )
            history = subsystem["history"]
            regime_by_date = _market_regime_labels(funded_bars)
            regime_field = "net_pnl_rub_per_1rub_daily_target"
            regime_diagnostics = {
                "method": "Prior-session-only classification: high volatility if 20-session realized volatility exceeds the median of up to 252 prior readings (minimum 60); otherwise trend if 63-session absolute cumulative log return / realized volatility >= 1.0; otherwise range. High volatility takes precedence. Exploratory diagnostic, not a Carver book rule.",
                "full": _market_regime_pnl_summary(history, regime_by_date, regime_field),
                "out_of_sample": _market_regime_pnl_summary(history, regime_by_date, regime_field, start_date=oos_start),
                "classified_observations": sum(row["date"] in regime_by_date for row in history),
                "unclassified_observations": sum(row["date"] not in regime_by_date for row in history),
            }
            per_instrument[secid] = {
                "market_regime_diagnostics": regime_diagnostics,
                "full": _series_metrics(history, "net_pnl_rub_per_1rub_daily_target"),
                "out_of_sample": _series_metrics(history, "net_pnl_rub_per_1rub_daily_target", start_date=oos_start),
                "gross_plus_funding_full": _series_metrics(history, "gross_plus_funding_rub_per_1rub_daily_target"),
                "cost_ticks_per_side": cost_ticks_per_side,
                "sample": subsystem["sample"],
                "daily_history": [
                    {
                        "date": row["date"],
                        "net_pnl_rub_per_1rub_daily_target": row["net_pnl_rub_per_1rub_daily_target"],
                    }
                    for row in history
                ],
                "six_month_segments": _six_month_segments(
                    history, "net_pnl_rub_per_1rub_daily_target", oos_start=oos_start
                ),
                "rolling_window_diagnostics": _rolling_window_diagnostics(
                    history, "net_pnl_rub_per_1rub_daily_target", oos_start=oos_start
                ),
                "positions_are_executable_contracts": False,
            }
            net_series[secid] = {
                row["date"]: float(row["net_pnl_rub_per_1rub_daily_target"])
                for row in history
            }
            gross_series[secid] = {
                row["date"]: float(row["gross_plus_funding_rub_per_1rub_daily_target"])
                for row in history
            }
        scenario_results[label] = {
            "rule_weights": weights,
            "instruments": per_instrument,
            "full_net_correlation": correlation_matrix(net_series),
            "oos_net_correlation": correlation_matrix(net_series, start_date=oos_start),
            "full_gross_plus_funding_correlation": correlation_matrix(gross_series),
            "oos_gross_plus_funding_correlation": correlation_matrix(gross_series, start_date=oos_start),
        }
    return {
        "status": "research_diagnostic_only",
        "normalization": "Each instrument separately targets 1 RUB daily cash volatility at forecast +10 before instrument weights/IDM; P/L is not account return.",
        "out_of_sample_common_start": oos_start,
        "forecast_lag_sessions": forecast_lag_sessions,
        "cost_model": "Official MOEX SWAPRATE × exact LOTVOLUME; Finam 0.08% sell fee; one tick per execution side modeled proxy.",
        "scenarios": scenario_results,
        "positions_generated": False,
        "capital_or_portfolio_risk_sizing_performed": False,
        "limitations": [
            "Alternative rule weights are diagnostic perturbations, not book-prescribed or approved weights.",
            "No scenario is selected by profitability; all are reported side by side.",
            "One-RUB daily risk normalization is not account capital or portfolio target risk.",
            "Fractional positions are not executable contracts; no instrument weights, IDM allocation, capital multiplier, buffering or contract rounding.",
            "Tick costs are modeled proxies, not observed historical fills; actual spread, exchange fees, taxes and financing are not included.",
            "Volatility estimator follows current public pysystemtrade conventions, not a fully verified transcription of the book text.",
        ],
    }
