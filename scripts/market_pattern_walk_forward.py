#!/usr/bin/env python3
"""Annual walk-forward audit of OHLCV patterns; research only, no execution."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.price_prediction_engine import HORIZONS, load_data, make_samples
    from scripts.market_pattern_discovery import make_candidates, match
except ModuleNotFoundError:
    from price_prediction_engine import HORIZONS, load_data, make_samples
    from market_pattern_discovery import make_candidates, match

COSTS = (10.0, 20.0, 30.0)
TEST_YEARS = (2024, 2025, 2026)
MIN_TRAIN_EVENTS = 100
MIN_VALIDATION_EVENTS = 50
MIN_TRAIN_TRADES = 30
MIN_VALIDATION_TRADES = 20
PRESELECT = 40
KEEP_PER_HORIZON_YEAR = 10


def period_samples(samples, start: str, end: str):
    return [s for s in samples if start <= s["sample_date"] <= end and s["target_date"] <= end]


def sample_stats(samples, direction: int, cost_bps: float):
    if not samples:
        return {"n": 0}
    net = [(float(s["y"]) * direction - cost_bps / 10000.0) * 10000 for s in samples]
    gains, losses = sum(x for x in net if x > 0), abs(sum(x for x in net if x < 0))
    return {"n": len(net), "mean_net_bps": statistics.fmean(net),
            "median_net_bps": statistics.median(net),
            "win_rate_net_pct": statistics.fmean(x > 0 for x in net) * 100,
            "profit_factor_net": gains / losses if losses else ("infinite" if gains else None)}


def build_period_trades(histories, sample_lookup, horizon: int, candidate, start: str, end: str):
    """Signal at close; next open entry; Hth held session close exit; no overlap per symbol."""
    all_trades = []
    for symbol, rows in histories.items():
        by_date = sample_lookup.get(symbol, {})
        next_available = 20
        for i in range(20, len(rows) - horizon):
            signal_date = rows[i]["date"]
            if signal_date < start or signal_date > end or i < next_available:
                continue
            sample = by_date.get(signal_date)
            if sample is None or not match(sample, candidate):
                continue
            entry_i, exit_i = i + 1, i + horizon
            if rows[entry_i]["date"] > end or rows[exit_i]["date"] > end:
                continue
            entry, exit_price = float(rows[entry_i]["open"]), float(rows[exit_i]["close"])
            if not (math.isfinite(entry) and math.isfinite(exit_price) and entry > 0 and exit_price > 0):
                continue
            gross = (exit_price / entry - 1.0) * candidate["direction_value"]
            all_trades.append({"symbol": symbol, "signal_date": signal_date,
                               "entry_date": rows[entry_i]["date"], "exit_date": rows[exit_i]["date"],
                               "gross_return": gross})
            next_available = exit_i + 1
    all_trades.sort(key=lambda t: (t["entry_date"], t["symbol"]))
    return all_trades


def trade_stats(trades, cost_bps: float):
    if not trades:
        return {"trades": 0}
    net = [(float(t["gross_return"]) - cost_bps / 10000.0) * 10000 for t in trades]
    gains, losses = sum(x for x in net if x > 0), abs(sum(x for x in net if x < 0))
    return {"trades": len(net), "mean_net_bps": statistics.fmean(net),
            "median_net_bps": statistics.median(net),
            "win_rate_net_pct": statistics.fmean(x > 0 for x in net) * 100,
            "profit_factor_net": gains / losses if losses else ("infinite" if gains else None),
            "first_entry_date": trades[0]["entry_date"], "last_exit_date": trades[-1]["exit_date"]}


def symbol_stability(trades, cost_bps: float):
    grouped = defaultdict(list)
    for trade in trades:
        grouped[trade["symbol"]].append(trade)
    metrics = {sym: trade_stats(rows, cost_bps) for sym, rows in sorted(grouped.items())}
    qualified = [v for v in metrics.values() if v.get("trades", 0) >= 3]
    return {"instruments_traded": len(metrics),
            "instruments_with_at_least_3_trades": len(qualified),
            "positive_instruments_at_least_3_trades": sum(v["mean_net_bps"] > 0 for v in qualified),
            "median_instrument_mean_net_bps_at_least_3_trades":
                statistics.median([v["mean_net_bps"] for v in qualified]) if qualified else None}


def select_for_year(histories, samples_by_symbol, horizon: int, train_start: str,
                    train_end: str, val_start: str, val_end: str, test_start: str, test_end: str):
    all_samples = [s for rows in samples_by_symbol.values() for s in rows]
    train = period_samples(all_samples, train_start, train_end)
    validation = period_samples(all_samples, val_start, val_end)
    test = period_samples(all_samples, test_start, test_end)
    if len(train) < MIN_TRAIN_EVENTS or len(validation) < MIN_VALIDATION_EVENTS:
        return {"status": "insufficient_samples", "sample_counts":
                {"train": len(train), "validation": len(validation), "test": len(test)}, "candidates": []}

    candidates = []
    for candidate in make_candidates(train):
        tr = [s for s in train if match(s, candidate)]
        va = [s for s in validation if match(s, candidate)]
        if len(tr) < MIN_TRAIN_EVENTS or len(va) < MIN_VALIDATION_EVENTS:
            continue
        direction = 1 if statistics.fmean(float(s["y"]) for s in tr) >= 0 else -1
        tr_stat, va_stat = sample_stats(tr, direction, 10.0), sample_stats(va, direction, 10.0)
        if tr_stat["mean_net_bps"] <= 0 or va_stat["mean_net_bps"] <= 0:
            continue
        candidates.append({**candidate, "direction_value": direction,
                           "direction": "LONG" if direction == 1 else "SHORT",
                           "train_event_stats": tr_stat, "validation_event_stats": va_stat})
    candidates.sort(key=lambda c: (c["validation_event_stats"]["mean_net_bps"],
                                   c["validation_event_stats"]["n"]), reverse=True)
    candidates = candidates[:PRESELECT]

    sample_lookup = {sym: {s["sample_date"]: s for s in rows} for sym, rows in samples_by_symbol.items()}
    evaluated = []
    for candidate in candidates:
        train_trades = build_period_trades(histories, sample_lookup, horizon, candidate, train_start, train_end)
        val_trades = build_period_trades(histories, sample_lookup, horizon, candidate, val_start, val_end)
        if len(train_trades) < MIN_TRAIN_TRADES or len(val_trades) < MIN_VALIDATION_TRADES:
            continue
        train_stat, val_stat = trade_stats(train_trades, 10.0), trade_stats(val_trades, 10.0)
        if train_stat["mean_net_bps"] <= 0 or val_stat["mean_net_bps"] <= 0:
            continue
        evaluated.append({**candidate, "train_trade_stats_at_10bps": train_stat,
                          "validation_trade_stats_at_10bps": val_stat, "_rank": val_stat["mean_net_bps"]})
    evaluated.sort(key=lambda c: (c["_rank"], c["validation_trade_stats_at_10bps"]["trades"]), reverse=True)
    frozen = evaluated[:KEEP_PER_HORIZON_YEAR]
    for rank, candidate in enumerate(frozen, 1):
        candidate["validation_rank"] = rank
        candidate.pop("_rank", None)
        candidate.pop("direction_value", None)

    results = []
    for item in frozen:
        candidate = {**item, "direction_value": 1 if item["direction"] == "LONG" else -1}
        test_trades = build_period_trades(histories, sample_lookup, horizon, candidate, test_start, test_end)
        by_cost = {str(int(cost)): trade_stats(test_trades, cost) for cost in COSTS}
        results.append({"validation_rank": item["validation_rank"], "pattern": item["description"],
                        "direction": item["direction"], "conditions": item["conditions"],
                        "train_trade_stats_at_10bps": item["train_trade_stats_at_10bps"],
                        "validation_trade_stats_at_10bps": item["validation_trade_stats_at_10bps"],
                        "test_trade_results_by_cost_bps": by_cost,
                        "test_symbol_stability_at_30bps": symbol_stability(test_trades, 30.0),
                        "test_trades_are_non_overlapping_per_instrument": True})
    return {"status": "completed", "sample_counts":
            {"train": len(train), "validation": len(validation), "test": len(test)},
            "candidate_pool_after_sample_screen": len(candidates),
            "frozen_candidate_count": len(results), "candidates": results}


def run(data_dir: Path, calendar_path: Path, out_dir: Path):
    histories, coverage = load_data(data_dir, calendar_path)
    calendar = json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"] = bool(calendar.get("coverage_complete", False))
    coverage["unmapped_calendar_dates"] = calendar.get("unmapped_calendar_dates", 0)
    horizon_reports = []
    for horizon in HORIZONS:
        samples_by_symbol = {symbol: make_samples(rows, symbol, horizon)
                             for symbol, rows in histories.items()}
        year_reports = []
        for year in TEST_YEARS:
            train_end = f"{year-2}-12-31"
            val_start, val_end = f"{year-1}-01-01", f"{year-1}-12-31"
            test_start, test_end = f"{year}-01-01", f"{year}-12-31"
            result = select_for_year(histories, samples_by_symbol, horizon, "2021-01-01",
                                     train_end, val_start, val_end, test_start, test_end)
            year_reports.append({"test_year": year, "train_period": ["2021-01-01", train_end],
                                 "validation_period": [val_start, val_end],
                                 "test_period": [test_start, test_end], **result})
        horizon_reports.append({"horizon_sessions": horizon, "walk_forward_years": year_reports})

    summary = {}
    for h in horizon_reports:
        summary[str(h["horizon_sessions"])] = {}
        for yr in h["walk_forward_years"]:
            candidates = yr.get("candidates", [])
            summary[str(h["horizon_sessions"])][str(yr["test_year"])] = {
                "selected": len(candidates),
                "positive_at_30bps_with_30plus_trades": sum(
                    c["test_trade_results_by_cost_bps"].get("30", {}).get("trades", 0) >= 30 and
                    c["test_trade_results_by_cost_bps"].get("30", {}).get("mean_net_bps", 0) > 0
                    for c in candidates)}
    report = {"run_date": date.today().isoformat(),
              "module": "Annual Walk-Forward Frozen Pattern Audit v1",
              "read_only": True, "live_trading": False, "broker_access": False,
              "data_source": "existing persisted MOEX daily candle snapshot; no candle download",
              "universe": coverage, "horizons": horizon_reports,
              "method": {
                  "test_years": list(TEST_YEARS),
                  "for_each_test_year": "Rebuild q20/q80 candidate thresholds using only data through year-2; direction from training; rank and freeze using year-1 validation; evaluate once on the test year.",
                  "candidate_screen": f"Train and validation event samples >= {MIN_TRAIN_EVENTS}/{MIN_VALIDATION_EVENTS}; positive sample expectancy after 10 bps; preselect {PRESELECT}; then require non-overlapping train/validation trades >= {MIN_TRAIN_TRADES}/{MIN_VALIDATION_TRADES} and positive trade expectancy after 10 bps; keep top {KEEP_PER_HORIZON_YEAR} by validation trade expectancy.",
                  "execution": "Signal at session close, enter next session open, exit at close of Hth held session; one open trade per instrument per candidate; test trades must enter and exit within the test year.",
                  "costs_round_trip_bps": list(COSTS), "test_not_used_for_selection": True},
              "summary_positive_candidates_at_30bps": summary,
              "interpretation_warnings": [
                  "Each year's candidates are re-selected using only prior data; the test year is never used for selection.",
                  "2024, 2025 and 2026 are distinct test windows, but adjacent walk-forward training/validation windows overlap; results are not statistically independent.",
                  "A year with zero candidates is a valid negative research result.",
                  "Different instruments can trade simultaneously; no combined portfolio return, CAGR or drawdown is reported.",
                  "2026 is partial through the last stored candle; trades crossing year boundaries are excluded.",
                  "Costs are flat assumptions; no verified ticker-specific fees, slippage, dividends, corporate actions, taxes, financing or short-borrow costs.",
                  "Calendar mapping is incomplete and survivorship bias may remain. Equities only; futures are not tested.",
                  "Research only; no broker connection, capital allocation, or live orders."]}
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "market_pattern_walk_forward_report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"instruments": coverage["instruments"],
                      "positive_candidates_at_30bps": summary, "report": str(path)}, ensure_ascii=False))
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
