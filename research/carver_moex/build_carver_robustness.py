"""Build time-segment and EWMAC rule-weight robustness diagnostics."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from research.carver_moex.build_carver_idm_sensitivity import build_report as build_idm_report
from research.carver_moex.carver_robustness import (
    build_idm_segment_summary,
    build_research_readiness,
    build_rule_weight_sensitivity,
    build_rule_weight_subsystem_pnl_sensitivity,
    build_portfolio_weight_idm_sensitivity,
)


def build_robustness_report(
    backtest: dict,
    market_payload: dict | None = None,
    funding_payloads: dict | None = None,
) -> dict:
    idm = build_idm_report(backtest)
    ewmac = backtest.get("carver_ewmac_forecasts", [])
    rule_sensitivity = build_rule_weight_sensitivity(ewmac)
    idm_segments = {
        name: build_idm_segment_summary(report)
        for name, report in idm["reports"].items()
    }
    pnl_sensitivity = None
    portfolio_sensitivity = None
    if market_payload is not None and funding_payloads is not None:
        pnl_sensitivity = build_rule_weight_subsystem_pnl_sensitivity(
            market_payload, funding_payloads, backtest["instruments"], ewmac
        )
        portfolio_sensitivity = build_portfolio_weight_idm_sensitivity(
            pnl_sensitivity, idm["reports"]
        )
    return {
        "schema_version": 1,
        "status": "research_diagnostic_only",
        "rule_weight_sensitivity": rule_sensitivity,
        "rule_weight_subsystem_pnl_sensitivity": pnl_sensitivity,
        "portfolio_weight_idm_sensitivity": portfolio_sensitivity,
        "idm_time_segments": idm_segments,
        "research_readiness": build_research_readiness(market_payload, funding_payloads),
        "candidate_instrument_weights_are_approved": False,
        "ewmac_rule_weights_are_approved": False,
        "walk_forward_evaluation": {
            "status": "causal_fixed_scenario_walk_forward",
            "evaluation_windows": "Non-overlapping calendar half-years, with partial first/last windows retained and explicitly dated.",
            "parameters": "Four rule-weight scenarios are declared in advance and held fixed; no weights are optimized or refit on evaluation windows.",
            "causal_state": [
                "Daily EWMAC forecasts use current and prior prices only.",
                "Pooled weekly FDM is estimated from strictly earlier instrument-week observations and shared across instruments.",
                "Subsystem positions use the prior session forecast, prior session percentage volatility, and prior available weekly FDM.",
                "Funding and P/L are applied on the current official settlement date; future observations are not used to revise prior P/L.",
            ],
            "validation": "A future-data perturbation test changes only prices, funding and rule forecasts after a cutoff and asserts that all completed earlier half-year metrics remain identical.",
            "interpretation": "This is a fixed-parameter causal walk-forward evaluation, not an adaptive parameter-selection exercise or proof of live performance.",
        },
        "positions_generated": False,
        "capital_or_risk_sizing_performed": False,
        "limitations": [
            "Calendar-year IDM summaries describe the causal, smoothed series and do not imply independent yearly samples.",
            "The correlation snapshots remain annual expanding estimates, held between refits.",
            "EWMAC alternatives are sensitivity cases, not book-prescribed or approved weights.",
            "No weight scenario is selected or optimized using profitability.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--market-input")
    parser.add_argument("--funding", nargs="+")
    args = parser.parse_args()
    backtest = json.loads(Path(args.input).read_text(encoding="utf-8"))
    market_payload = (
        json.loads(Path(args.market_input).read_text(encoding="utf-8"))
        if args.market_input else None
    )
    funding_payloads = None
    if args.funding:
        items = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.funding]
        funding_payloads = {item["instrument"]: item for item in items}
    report = build_robustness_report(backtest, market_payload, funding_payloads)
    Path(args.output).write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "status": report["status"],
        "instruments": list(report["rule_weight_sensitivity"]["instruments"]),
        "idm_sources": list(report["idm_time_segments"]),
        "pnl_sensitivity_built": report["rule_weight_subsystem_pnl_sensitivity"] is not None,
        "positions_generated": False,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
