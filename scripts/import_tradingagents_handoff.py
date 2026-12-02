"""Convert a TradingAgents handoff into independent Portfolio System reports.

The converter preserves source OOS windows and metrics. It does not promote
strategies; source decisions remain insufficient evidence.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from scripts.validate_strategy_report import validate_report


def convert_handoff(
    handoff: dict[str, Any],
    source_report: dict[str, Any],
    *,
    commit_sha: str,
    run_url: str,
    created_at_utc: str,
) -> list[dict[str, Any]]:
    if handoff.get("report_type") != "moex_strategy_research_handoff":
        raise ValueError("unsupported handoff report_type")
    if handoff.get("status") != "HISTORICAL_BACKTEST_COMPLETED":
        raise ValueError("source backtest is not completed")
    proposals = source_report.get("researcher_proposals", {}).get("candidates", [])
    candidates = {item["id"]: item for item in proposals}
    results = handoff.get("candidate_results", {})
    if not results or set(results) != set(candidates):
        raise ValueError("candidate definitions and results do not match")

    quality_by_symbol = handoff.get("data_quality", {})
    symbols = sorted(handoff.get("successful_tickers", []))
    if not symbols or set(symbols) != set(quality_by_symbol):
        raise ValueError("data-quality coverage does not match successful tickers")

    source_instruments = source_report.get("instruments", {})
    reports = []
    for strategy_id, result in sorted(results.items()):
        definition = candidates[strategy_id]
        instruments = result.get("instruments", [])
        if {item.get("ticker") for item in instruments} != set(symbols):
            raise ValueError(f"{strategy_id}: instrument coverage mismatch")

        windows = []
        benchmarks = []
        data_starts, data_ends = [], []
        short_windows = []
        for instrument in instruments:
            ticker = instrument["ticker"]
            strategy_source = source_instruments[ticker]["strategies"][strategy_id]
            data_starts.append(strategy_source["data_start"])
            data_ends.append(strategy_source["data_end"])
            for index, window in enumerate(instrument.get("walk_forward_windows", []), 1):
                metrics = window["metrics"]
                windows.append({
                    "name": f"{ticker}-wf-{index}",
                    "start_date": window["start"],
                    "end_date": window["end"],
                    "observations": int(window["observations"]),
                    "return_pct": float(metrics["total_return_pct"]),
                    "max_drawdown_pct": min(0.0, float(metrics["max_drawdown_pct"])),
                    "sharpe": float(metrics["sharpe_rf0"]),
                })
            short_windows.extend(
                f"{ticker}: {window['start']}..{window['end']} ({window['observations']} observations)"
                for window in instrument.get("walk_forward_windows", [])
                if int(window["observations"]) < 20
            )
            benchmarks.append({
                "name": f"{ticker}-buy-and-hold",
                "return_pct": float(instrument["buy_hold_return_pct"]),
                "strategy_oos_return_pct": float(instrument["oos_return_pct"]),
                "strategy_max_drawdown_pct": float(instrument["max_drawdown_pct"]),
                "strategy_sharpe": float(instrument["sharpe_rf0"]),
                "ticker": ticker,
            })

        parameters = {
            key: value for key, value in definition.items()
            if key not in {"id", "family", "rule"}
        }
        quality = {
            "duplicates": sum(int(quality_by_symbol[s].get("duplicates", 0)) for s in symbols),
            "invalid_ohlc": sum(int(quality_by_symbol[s].get("invalid_ohlc", 0)) for s in symbols),
            # The source does not publish a missing-observation count. Keep it unknown.
            "missing_observations": None,
            "notes": [
                "Missing-observation count was not supplied by the source and is unknown.",
                *([ "Short walk-forward segments retained but not treated as full evaluation windows: " + "; ".join(short_windows) ] if short_windows else [ "No short walk-forward segments (<20 observations) were detected." ]),
                "All figures are historical simulations; no corporate-action adjustment or live execution is implied.",
            ],
        }
        source_audits = [
            source_instruments[s]["strategies"][strategy_id].get("audit", {}).get("status")
            for s in symbols
        ]
        audit_status = "PASSED" if source_audits and all(x == "PASS" for x in source_audits) else "FAILED"
        report = {
            "schema_version": "1.0",
            "report_id": f"tradingagents-{commit_sha[:12]}-{strategy_id}",
            "created_at_utc": created_at_utc,
            "source": {
                "repository": "vkazarin763-cloud/moex-tradingagents",
                "commit_sha": commit_sha,
                "run_url": run_url,
            },
            "market_data": {
                "exchange": "MOEX",
                "timeframe": "1d",
                "start_date": min(data_starts),
                "end_date": max(data_ends),
                "symbols": symbols,
                "quality": quality,
            },
            "candidate": {
                "strategy_id": strategy_id,
                "family": definition["family"],
                "rule": definition["rule"],
                "parameters": parameters,
                "direction": "LONG_SHORT",
                "signal_timing": handoff["methodology"]["note"],
            },
            "evaluation": {
                "execution": {
                    "delay_bars": int(handoff["methodology"]["execution_delay_bars"]),
                    "commission_bps_per_side": float(handoff["cost_assumptions"]["commission_bps_per_side"]),
                    "slippage_bps_per_side": float(handoff["cost_assumptions"]["slippage_bps_per_side"]),
                },
                "windows": windows,
                "benchmarks": benchmarks,
            },
            "audit": {
                "status": "PASSED_WITH_WARNINGS" if audit_status == "PASSED" else "FAILED",
                "checks": [
                    "Source instrument/candidate audits checked independently for every included instrument.",
                    "Chronological walk-forward windows and one-bar execution delay preserved.",
                ],
                "limitations": list(handoff.get("limitations", [])) + quality["notes"],
            },
            "decision": {
                "status": "INSUFFICIENT_EVIDENCE",
                "reason": "The source explicitly blocks production promotion; independent Portfolio System revalidation remains mandatory.",
            },
        }
        errors = validate_report(report)
        if errors:
            raise ValueError(f"{strategy_id}: converted report failed schema: {'; '.join(errors)}")
        reports.append(report)
    return reports


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--source-report", type=Path, required=True)
    parser.add_argument("--commit-sha", required=True)
    parser.add_argument("--run-url", required=True)
    parser.add_argument("--created-at-utc", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    handoff = json.loads(args.handoff.read_text(encoding="utf-8"))
    source = json.loads(args.source_report.read_text(encoding="utf-8"))
    reports = convert_handoff(
        handoff, source, commit_sha=args.commit_sha, run_url=args.run_url,
        created_at_utc=args.created_at_utc,
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for report in reports:
        path = args.output_dir / f"{report['candidate']['strategy_id']}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Converted and schema-validated {len(reports)} candidate reports.")
    print("All decisions remain INSUFFICIENT_EVIDENCE; paper registry stays blocked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
