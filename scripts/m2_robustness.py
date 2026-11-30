#!/usr/bin/env python3
"""Walk-forward robustness check for M2 share strategies. Read-only research only."""
from __future__ import annotations
import csv
import json
from datetime import date
from pathlib import Path
from m2_backtest import (
    MAX_INSTRUMENTS, MIN_BARS, audit_price_data, backtest,
    build_ranking_summary, load_candidates, load_history, strategy_positions, evaluate,
)

# Three consecutive, non-overlapping out-of-sample windows after the initial 70% warm-up.
WINDOWS = ((0.70, 0.80), (0.80, 0.90), (0.90, 1.00))
STRATEGIES = ("buy_hold", "sma_trend", "donchian_20", "mean_reversion")


def evaluate_windows(bars: list[dict], symbol: str, quality_status: str) -> list[dict]:
    n = len(bars)
    output = []
    positions = {name: ([1] * n if name == "buy_hold" else strategy_positions(bars, name))
                 for name in STRATEGIES}
    for window_no, (lo, hi) in enumerate(WINDOWS, start=1):
        start = int(n * lo)
        end = min(n, int(n * hi))
        if end - start < 25:
            continue
        segment = bars[start:end]
        for name in STRATEGIES:
            # Positions are computed on the complete past-and-present series; each
            # window uses only signals from its own dates and returns after each close.
            metrics = evaluate(segment, positions[name][start:end], 0)
            output.append({
                "symbol": symbol, "strategy": name, "window": window_no,
                "start_date": segment[0]["date"], "end_date": segment[-1]["date"],
                "data_quality_status": quality_status,
                "ranking_eligible": quality_status == "no_flags",
                **metrics,
            })
    return output


def summarize(rows: list[dict]) -> dict:
    eligible = [r for r in rows if r["ranking_eligible"]]
    result = {}
    for name in STRATEGIES:
        group = [r for r in eligible if r["strategy"] == name]
        returns = [float(r["total_return"]) for r in group]
        result[name] = {
            "instrument_window_count": len(group),
            "positive_windows": sum(x > 0 for x in returns),
            "median_window_return": sorted(returns)[len(returns)//2] if returns else None,
            "mean_window_return": round(sum(returns)/len(returns), 6) if returns else None,
            "mean_max_drawdown": round(sum(float(r["max_drawdown"]) for r in group)/len(group), 6) if group else None,
        }
    # Count instruments with positive results in at least two of the three windows.
    consistency = {}
    for name in STRATEGIES:
        by_symbol = {}
        for r in eligible:
            if r["strategy"] == name:
                by_symbol.setdefault(r["symbol"], []).append(float(r["total_return"]))
        consistency[name] = {
            "instruments_tested": len(by_symbol),
            "positive_in_at_least_two_windows": sum(sum(x > 0 for x in vals) >= 2 for vals in by_symbol.values()),
        }
    return {
        "policy": "Only instruments with no unresolved M2 raw-price audit flags enter aggregate robustness summaries. Flagged instruments remain visible in raw rows.",
        "strategies": result,
        "consistency": consistency,
    }


def main() -> int:
    candidates = load_candidates()[:MAX_INSTRUMENTS]
    rows = []
    checked = 0
    excluded = []
    for item in candidates:
        bars = load_history(item)
        if len(bars) < MIN_BARS:
            excluded.append({"symbol": item["symbol"], "reason": "insufficient_history", "bars": len(bars)})
            continue
        audit = audit_price_data(item["symbol"], bars)
        checked += 1
        if audit["status"] != "no_flags":
            excluded.append({"symbol": item["symbol"], "reason": "review_required", "event_count": audit["event_count"]})
        rows.extend(evaluate_windows(bars, item["symbol"], audit["status"]))
        print(f"ROBUSTNESS {item['symbol']}: {audit['status']} — {len(bars)} bars")
    if not rows:
        raise RuntimeError("No instruments available for robustness windows")
    report = {
        "run_date": date.today().isoformat(),
        "source": "public MOEX ISS daily candles",
        "read_only": True,
        "method": {
            "windows": [{"window": i, "start_fraction": lo, "end_fraction": hi} for i, (lo, hi) in enumerate(WINDOWS, 1)],
            "description": "Three consecutive non-overlapping out-of-sample windows covering 70%-100% of each history. Indicators are calculated chronologically; no future bars are used for a signal.",
            "costs": "Same 5 bps fee + 5 bps slippage per position change as M2.",
            "limitations": ["Raw prices; corporate-action and dividend adjustment not verified.", "SHORT is hypothetical; borrow availability is not checked.", "Short windows can be noisy and are not proof of future performance."],
        },
        "selection": {"selected_for_probe": len(candidates), "instruments_audited": checked, "excluded_or_flagged": excluded},
        "summary": summarize(rows),
        "results": rows,
    }
    out = Path("reports")
    out.mkdir(exist_ok=True)
    (out / "m2_robustness.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = ["symbol", "strategy", "window", "start_date", "end_date", "data_quality_status", "ranking_eligible", "observations", "total_return", "cagr", "max_drawdown", "sharpe", "position_changes"]
    with (out / "m2_robustness.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print("ROBUSTNESS SUMMARY:", json.dumps(report["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
