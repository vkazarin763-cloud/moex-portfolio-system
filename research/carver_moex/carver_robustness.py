"""Robustness diagnostics for EWMAC rule-weight and IDM sensitivities.

All alternative weights are explicitly labelled exploratory. This module does
not choose weights, optimize performance, create positions, or calculate P/L.
"""
from __future__ import annotations

import math
from statistics import mean

from research.carver_moex.carver_forecast_combination import build_pooled_weekly_fdm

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
            "This compares forecast stability only; it does not recalculate subsystem P/L, IDM or contract positions.",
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
