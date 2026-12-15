"""Build time-segment and EWMAC rule-weight robustness diagnostics."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from research.carver_moex.build_carver_idm_sensitivity import build_report as build_idm_report
from research.carver_moex.carver_robustness import (
    build_idm_segment_summary, build_rule_weight_sensitivity,
    build_rule_weight_subsystem_pnl_sensitivity,
)


def build_robustness_report(backtest: dict, market_payload: dict | None = None, funding_payloads: dict | None = None) -> dict:
    idm = build_idm_report(backtest)
    ewmac = backtest.get("carver_ewmac_forecasts", [])
    rule_sensitivity = build_rule_weight_sensitivity(ewmac)
    idm_segments = {
        name: build_idm_segment_summary(report)
        for name, report in idm["reports"].items()
    }
    return {
        "schema_version": 1,
        "status": "research_diagnostic_only",
        "rule_weight_sensitivity": rule_sensitivity,\n        "rule_weight_subsystem_pnl_sensitivity": pnl_sensitivity,
        "idm_time_segments": idm_segments,
        "candidate_instrument_weights_are_approved": False,
        "ewmac_rule_weights_are_approved": False,
        "positions_generated": False,
        "capital_or_risk_sizing_performed": False,
        "limitations": [
            "Calendar-year IDM summaries describe the causal, smoothed series and do not imply independent yearly samples.",
            "The correlation snapshots remain annual expanding estimates, held between refits.",
            "EWMAC alternatives compare forecast diagnostics only; subsystem returns and P/L are not recalculated for each alternative.",
            "No weight scenario is selected or optimized using profitability.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)\n    parser.add_argument("--market-input")\n    parser.add_argument("--funding", nargs="+")
    args = parser.parse_args()
    backtest = json.loads(Path(args.input).read_text(encoding="utf-8"))
    market_payload = json.loads(Path(args.market_input).read_text(encoding="utf-8")) if args.market_input else None\n    funding_payloads = None\n    if args.funding:\n        items = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.funding]\n        funding_payloads = {item["instrument"]: item for item in items}\n    report = build_robustness_report(backtest, market_payload, funding_payloads)
    Path(args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "instruments": list(report["rule_weight_sensitivity"]["instruments"]),
        "idm_sources": list(report["idm_time_segments"]),
        "positions_generated": False,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
