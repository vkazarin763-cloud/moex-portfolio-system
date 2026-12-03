#!/usr/bin/env python3
"""Event-driven backtest of validation-frozen OHLCV patterns; research only."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.price_prediction_engine import HORIZONS, TEST_START, features, load_data, split_samples, make_samples
    from scripts.market_pattern_discovery import match
    from scripts.market_pattern_robustness import select_frozen, BASE_COSTS
except ModuleNotFoundError:
    from price_prediction_engine import HORIZONS, TEST_START, features, load_data, split_samples, make_samples
    from market_pattern_discovery import match
    from market_pattern_robustness import select_frozen, BASE_COSTS

def build_trades(rows: list[dict[str, Any]], symbol: str, horizon: int, candidate: dict[str, Any]):
    """Signal at close i; enter next open; exit at close of the Hth held session."""
    trades = []
    next_available = 20
    for i in range(20, len(rows) - horizon):
        if i < next_available or rows[i]["date"] < TEST_START:
            continue
        x = features(rows, i)
        sample = {"x": x}
        if not match(sample, candidate):
            continue
        entry_i, exit_i = i + 1, i + horizon
        entry = float(rows[entry_i]["open"])
        exit_price = float(rows[exit_i]["close"])
        if not math.isfinite(entry) or not math.isfinite(exit_price) or entry <= 0 or exit_price <= 0:
            continue
        direction = candidate["direction_value"]
        gross = (exit_price / entry - 1.0) * direction
        trades.append({
            "symbol": symbol, "signal_date": rows[i]["date"],
            "entry_date": rows[entry_i]["date"], "exit_date": rows[exit_i]["date"],
            "direction": candidate["direction"], "entry_price": entry,
            "exit_price": exit_price, "gross_return": gross,
        })
        # One position per symbol for this candidate; no overlapping trades.
        next_available = exit_i + 1
    return trades

def max_drawdown(equity: list[float]) -> float:
    peak = 1.0
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1.0)
    return worst

def summarize_trades(trades: list[dict[str, Any]], cost_bps: float):
    if not trades:
        return {"trades": 0}
    cost = cost_bps / 10000.0
    net = [t["gross_return"] - cost for t in trades]
    winners = [x for x in net if x > 0]
    losers = [x for x in net if x < 0]
    return {
        "trades": len(trades),
        "mean_net_bps": statistics.fmean(net) * 10000,
        "median_net_bps": statistics.median(net) * 10000,
        "win_rate_net_pct": statistics.fmean(x > 0 for x in net) * 100,
        "profit_factor_net": sum(winners) / abs(sum(losers)) if losers else (None if not winners else "infinite"),
        "first_entry_date": trades[0]["entry_date"],
        "last_exit_date": trades[-1]["exit_date"],
    }

def summarize_instrument_sequence(trades: list[dict[str, Any]], cost_bps: float):
    if not trades:
        return {"trades": 0}
    cost = cost_bps / 10000.0
    net = [t["gross_return"] - cost for t in trades]
    equity = 1.0
    curve = [equity]
    for value in net:
        equity *= max(0.0, 1.0 + value)
        curve.append(equity)
    return {
        "trades": len(trades),
        "compounded_return_pct": (equity - 1.0) * 100,
        "max_drawdown_pct": max_drawdown(curve) * 100,
        "mean_net_bps": statistics.fmean(net) * 10000,
        "median_net_bps": statistics.median(net) * 10000,
    }

def evaluate_candidate(histories, horizon, candidate):
    all_trades = []
    by_symbol = {}
    for symbol, rows in histories.items():
        trades = build_trades(rows, symbol, horizon, candidate)
        if trades:
            by_symbol[symbol] = trades
            all_trades.extend(trades)
    all_trades.sort(key=lambda t: (t["entry_date"], t["symbol"]))
    return all_trades, by_symbol

def run(data_dir: Path, calendar_path: Path, out_dir: Path):
    histories, coverage = load_data(data_dir, calendar_path)
    calendar = json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"] = bool(calendar.get("coverage_complete", False))
    coverage["unmapped_calendar_dates"] = calendar.get("unmapped_calendar_dates", 0)
    horizon_reports = []
    for horizon in HORIZONS:
        samples = [s for symbol, rows in histories.items() for s in make_samples(rows, symbol, horizon)]
        parts = split_samples(samples)
        frozen = select_frozen(parts["train"], parts["validation"])
        candidate_reports = []
        for candidate in frozen:
            trades, by_symbol = evaluate_candidate(histories, horizon, candidate)
            costs = {}
            symbol_metrics = {}
            for cost in BASE_COSTS:
                costs[str(int(cost))] = summarize_trades(trades, cost)
                symbol_metrics[str(int(cost))] = {
                    sym: summarize_instrument_sequence(rows, cost) for sym, rows in sorted(by_symbol.items())
                }
            per_symbol_returns = [v["compounded_return_pct"] for v in symbol_metrics["30"].values() if v.get("trades", 0) > 0]
            per_symbol_drawdowns = [v["max_drawdown_pct"] for v in symbol_metrics["30"].values() if v.get("trades", 0) > 0]
            candidate_reports.append({
                "validation_rank": candidate["validation_rank"],
                "pattern": candidate["description"],
                "direction": candidate["direction"],
                "conditions": candidate["conditions"],
                "trade_results_by_cost_bps": costs,
                "per_instrument_at_30bps": symbol_metrics["30"],
                "instrument_summary_at_30bps": {
                    "instruments_traded": len(per_symbol_returns),
                    "positive_return_instruments": sum(x > 0 for x in per_symbol_returns),
                    "median_instrument_compounded_return_pct": statistics.median(per_symbol_returns) if per_symbol_returns else None,
                    "median_instrument_max_drawdown_pct": statistics.median(per_symbol_drawdowns) if per_symbol_drawdowns else None,
                },
                "trades_are_non_overlapping_per_instrument_for_this_candidate": True,
            })
        horizon_reports.append({
            "horizon_sessions": horizon,
            "selection": "Same top-10 candidates frozen by train/validation only; test trades do not select or alter candidates.",
            "candidate_count": len(candidate_reports),
            "candidates": candidate_reports,
        })
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "run_date": date.today().isoformat(),
        "module": "Event-Driven Frozen Pattern Trade Backtest v1.1",
        "read_only": True, "live_trading": False, "broker_access": False,
        "data_source": "existing persisted MOEX daily candle snapshot; no candle download",
        "universe": coverage,
        "test_period_start": TEST_START,
        "execution": {
            "signal": "Evaluate pattern using information available at session close",
            "entry": "Next instrument session open",
            "exit": "Close of the Hth held session; for H=1 this is the entry session close",
            "overlap": "At most one open position per instrument for each candidate; ignore signals while occupied",
            "long_return": "(exit close / entry open) - 1",
            "short_return": "(entry open - exit close) / entry open",
            "costs": "Flat round-trip stress of 10, 20 and 30 bps deducted per completed trade",
        },
        "horizons": horizon_reports,
        "interpretation_warnings": [
            "Each candidate is simulated independently. Candidate results are not combined into one portfolio.",
            "Aggregate trade statistics pool individual trade outcomes only; they do not compound trades across different instruments. Per-instrument compounded returns and drawdowns are shown separately, without annualizing short and unequal test histories.",
            "No combined equity curve, portfolio CAGR or portfolio drawdown is reported because no cross-instrument capital allocation model was specified.",
            "The 2026 test is partial. Candidate conditions and direction are frozen using training and validation only.",
            "Prior pattern mining across many hypotheses still creates multiple-testing risk.",
            "No verified dividends/corporate actions, market impact, ticker-specific fees, taxes, financing or short-borrow costs.",
            "Incomplete official session mapping and survivorship bias may remain. Dataset contains equities only, no futures.",
            "No stops, take-profits, portfolio allocation, leverage, broker connection or live orders.",
        ],
    }
    path = out_dir / "market_pattern_trade_backtest_report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({
        "instruments": coverage["instruments"],
        "candidate_counts": {str(r["horizon_sessions"]): r["candidate_count"] for r in horizon_reports},
        "report": str(path),
    }, ensure_ascii=False))
    return report

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="reports/multi_timeframe_candles")
    parser.add_argument("--calendar", default="reports/moex_stock_calendar.json")
    parser.add_argument("--output-dir", default="reports")
    args = parser.parse_args()
    run(Path(args.data_dir), Path(args.calendar), Path(args.output_dir))

if __name__ == "__main__":
    main()
