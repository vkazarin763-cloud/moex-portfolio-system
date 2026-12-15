"""Robustness diagnostics for EWMAC rule-weight and IDM sensitivities.

All alternative weights are explicitly labelled exploratory. This module does
not choose weights, optimize performance, create positions, or calculate P/L.
"""
from __future__ import annotations

import math
from statistics import mean, stdev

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


def build_rule_weight_subsystem_pnl_sensitivity(
    market_payload: dict,
    funding_payloads: dict[str, dict],
    instrument_summaries: list[dict],
    forecast_reports: list[dict],
    *,
    cost_ticks_per_side: float = 1.0,
) -> dict:
    """Recalculate normalized subsystem P/L for each explicit rule-weight case."""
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
            )
            history = subsystem["history"]
            per_instrument[secid] = {
                "full": _series_metrics(history, "net_pnl_rub_per_1rub_daily_target"),
                "out_of_sample": _series_metrics(history, "net_pnl_rub_per_1rub_daily_target", start_date=oos_start),
                "gross_plus_funding_full": _series_metrics(history, "gross_plus_funding_rub_per_1rub_daily_target"),
                "cost_ticks_per_side": cost_ticks_per_side,
                "sample": subsystem["sample"],
                "six_month_segments": _six_month_segments(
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
