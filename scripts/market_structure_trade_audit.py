#!/usr/bin/env python3
"""Non-overlapping trade audit for the pre-specified false-breakdown event."""
from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.price_prediction_engine import HORIZONS, TEST_START, load_data, make_samples, split_samples
    from scripts.market_structure_regime_discovery import structure_features
except ModuleNotFoundError:
    from price_prediction_engine import HORIZONS, TEST_START, load_data, make_samples, split_samples
    from market_structure_regime_discovery import structure_features

EVENT_FEATURE = "false_break_down_20"
COSTS_BPS = (10, 20, 30)
VALIDATION_START, VALIDATION_END = "2025-01-01", "2025-12-31"


def select_direction_from_train(histories, horizon):
    samples = [s for symbol, rows in histories.items()
               for s in make_samples(rows, symbol, horizon)]
    train = split_samples(samples)["train"]
    event_returns = [float(s["y"]) for s in train
                     if structure_features(histories[s["symbol"]],
                                           next(i for i, r in enumerate(histories[s["symbol"]])
                                                if r["date"] == s["sample_date"]))[EVENT_FEATURE] >= 0.5]
    if len(event_returns) < 30:
        raise ValueError(f"Insufficient training event sample for horizon {horizon}: {len(event_returns)}")
    mean_return = statistics.fmean(event_returns)
    return (1 if mean_return >= 0 else -1), len(event_returns), mean_return


def build_non_overlapping_trades(rows, symbol, horizon, direction, start_date, end_date=None):
    """Signal at close i, enter next open, exit at close after H held sessions."""
    trades, next_available = [], 20
    for i in range(20, len(rows) - horizon):
        signal_date = rows[i]["date"]
        if signal_date < start_date or (end_date and signal_date > end_date):
            continue
        entry_i, exit_i = i + 1, i + horizon
        if end_date and rows[exit_i]["date"] > end_date:
            continue
        if i < next_available:
            continue
        if structure_features(rows, i)[EVENT_FEATURE] < 0.5:
            continue
        entry, exit_price = float(rows[entry_i]["open"]), float(rows[exit_i]["close"])
        if not (math.isfinite(entry) and math.isfinite(exit_price) and entry > 0 and exit_price > 0):
            continue
        gross = (exit_price / entry - 1.0) * direction
        trades.append({
            "symbol": symbol, "signal_date": signal_date,
            "entry_date": rows[entry_i]["date"], "exit_date": rows[exit_i]["date"],
            "direction": "LONG" if direction == 1 else "SHORT",
            "gross_return": gross,
        })
        next_available = exit_i + 1
    return trades


def summarize(trades, cost_bps):
    if not trades:
        return {"trades": 0, "mean_net_bps": None, "median_net_bps": None,
                "win_rate_net_pct": None, "profit_factor_net": None}
    net = [t["gross_return"] * 10000 - cost_bps for t in trades]
    wins, losses = [x for x in net if x > 0], [x for x in net if x < 0]
    return {
        "trades": len(trades),
        "mean_net_bps": statistics.fmean(net),
        "median_net_bps": statistics.median(net),
        "win_rate_net_pct": statistics.fmean(x > 0 for x in net) * 100,
        "profit_factor_net": sum(wins) / abs(sum(losses)) if losses else (None if wins else 0.0),
    }


def grouped_metrics(trades, cost_bps, group_key):
    groups = defaultdict(list)
    for trade in trades:
        groups[group_key(trade)].append(trade)
    return {str(k): summarize(v, cost_bps) for k, v in sorted(groups.items())}


def run(data_dir: Path, calendar_path: Path, out_dir: Path):
    histories, coverage = load_data(data_dir, calendar_path)
    calendar = json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"] = bool(calendar.get("coverage_complete", False))
    coverage["unmapped_calendar_dates"] = calendar.get("unmapped_calendar_dates", 0)
    reports = []
    for horizon in (h for h in HORIZONS if h in (3, 5, 10)):
        direction, train_n, train_mean = select_direction_from_train(histories, horizon)
        periods = {
            "validation_2025": (VALIDATION_START, VALIDATION_END),
            "test_2026_partial": (TEST_START, None),
        }
        period_reports = {}
        for period, (start, end) in periods.items():
            trades = []
            for symbol, rows in histories.items():
                trades.extend(build_non_overlapping_trades(rows, symbol, horizon, direction, start, end))
            trades.sort(key=lambda t: (t["entry_date"], t["symbol"]))
            period_reports[period] = {
                "signal_count_non_overlapping": len(trades),
                "date_range": {
                    "first_entry": min((t["entry_date"] for t in trades), default=None),
                    "last_exit": max((t["exit_date"] for t in trades), default=None),
                },
                "by_cost_bps": {str(c): summarize(trades, c) for c in COSTS_BPS},
                "by_entry_year_at_30bps": grouped_metrics(trades, 30, lambda t: t["entry_date"][:4]),
                "by_instrument_at_30bps": grouped_metrics(trades, 30, lambda t: t["symbol"]),
                "instrument_breadth_at_30bps": {
                    "instruments_with_at_least_10_trades": sum(
                        v["trades"] >= 10 for v in grouped_metrics(trades, 30, lambda t: t["symbol"]).values()),
                    "positive_instruments_with_at_least_10_trades": sum(
                        v["trades"] >= 10 and v["mean_net_bps"] > 0
                        for v in grouped_metrics(trades, 30, lambda t: t["symbol"]).values()),
                },
            }
        reports.append({
            "horizon_sessions": horizon,
            "event": "20-session false breakdown: intraday low below prior 20-session low, close recovers above that prior low",
            "direction": "LONG" if direction == 1 else "SHORT",
            "direction_fixed_from_training_only": True,
            "training_event_count": train_n,
            "training_mean_gross_return_bps": train_mean * 10000,
            "periods": period_reports,
        })
    report = {
        "run_date": date.today().isoformat(),
        "module": "Non-overlapping False-Breakdown Trade Audit v1",
        "read_only": True, "live_trading": False, "broker_access": False,
        "data_source": "existing persisted MOEX daily candle snapshot; no candle download",
        "universe": coverage,
        "execution": {
            "signal": "At close after event bar",
            "entry": "Next instrument session open",
            "exit": "Close after 3, 5 or 10 held sessions",
            "overlap": "At most one position per instrument and horizon; signals ignored while position is open",
            "costs": "Flat round-trip stress of 10, 20 and 30 bps per trade",
            "direction": "Chosen once per horizon from training-period event mean; not changed using validation or test",
        },
        "selection_policy": "One pre-specified event family only; no candidate ranking or threshold tuning on validation/test.",
        "horizons": reports,
        "limitations": [
            "Pooled trade statistics are not portfolio returns, CAGR or drawdown; no capital allocation model is specified.",
            "2025 is validation and 2026 is a partial test; the latter is not a full independent year.",
            "The event definition was motivated by prior discovery, so research selection history and multiple-testing risk still exist.",
            "Flat costs do not model ticker-specific fees, spread, slippage, short borrow, financing, taxes or market impact.",
            "Calendar mapping is incomplete; survivorship bias and corporate actions may remain.",
            "Equities only; no futures. Research only; no broker or live orders.",
        ],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "false_breakdown_trade_audit_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({
        "horizons": {
            str(r["horizon_sessions"]): {
                p: {c: v["trades"] for c, v in r["periods"][p]["by_cost_bps"].items()}
                for p in r["periods"]
            } for r in reports
        }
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
