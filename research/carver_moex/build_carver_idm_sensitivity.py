"""Build an isolated IDM sensitivity report from a completed MOEX backtest JSON."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from research.carver_moex.carver_idm_sensitivity import build_idm_sensitivity

CANDIDATE_WEIGHTS = {
    "50/25/25": {"IMOEXF": 0.50, "CNYRUBF": 0.25, "USDRUBF": 0.25},
    "33.3/33.3/33.3": {"IMOEXF": 1 / 3, "CNYRUBF": 1 / 3, "USDRUBF": 1 / 3},
    "40/30/30": {"IMOEXF": 0.40, "CNYRUBF": 0.30, "USDRUBF": 0.30},
    "60/20/20": {"IMOEXF": 0.60, "CNYRUBF": 0.20, "USDRUBF": 0.20},
    "25/37.5/37.5": {"IMOEXF": 0.25, "CNYRUBF": 0.375, "USDRUBF": 0.375},
}

def build_report(backtest: dict) -> dict:
    subsystem = backtest["carver_subsystem_returns"]
    dates = sorted({row["date"] for instrument in subsystem["instruments"].values() for row in instrument["history"]})
    correlations = subsystem["correlations"]
    reports = {}
    for key in ("carver_weekly_instrument_correlation_net", "carver_weekly_instrument_correlation_gross_plus_funding"):
        source = correlations[key]
        reports[key] = build_idm_sensitivity(dates, source["history"], CANDIDATE_WEIGHTS, smoothing_span=125, maximum=2.5)
        reports[key]["correlation_source"] = key
        reports[key]["correlation_method"] = source["method"]
    return {
        "schema_version": 1,
        "status": "research_diagnostic_only",
        "source_backtest_status": backtest.get("status"),
        "instruments": ["IMOEXF", "CNYRUBF", "USDRUBF"],
        "candidate_weights_are_approved": False,
        "positions_generated": False,
        "capital_or_risk_sizing_performed": False,
        "reports": reports,
        "limitations": [
            "Candidate instrument weights are sensitivity cases, not book-prescribed or approved weights.",
            "Correlation histories are based on provisional equal-weight EWMAC subsystem returns.",
            "No portfolio positions, capital sizing, or trading P/L are calculated by this report.",
            "125 is the public pysystemtrade IDM smoothing convention used here, not asserted as a literal book constant.",
        ],
    }

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    backtest = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = build_report(backtest)
    Path(args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "latest": {name: result["latest"] for name, result in report["reports"].items()}, "positions_generated": False}, ensure_ascii=False))

if __name__ == "__main__":
    main()
