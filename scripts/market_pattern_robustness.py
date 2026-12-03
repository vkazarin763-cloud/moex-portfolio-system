#!/usr/bin/env python3
"""Strict robustness checks for validation-frozen OHLCV patterns; research only."""
from __future__ import annotations
import argparse, json, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.price_prediction_engine import HORIZONS, load_data, make_samples, split_samples
    from scripts.market_pattern_discovery import FEATURES, make_candidates, match, stats
except ModuleNotFoundError:
    from price_prediction_engine import HORIZONS, load_data, make_samples, split_samples
    from market_pattern_discovery import FEATURES, make_candidates, match, stats

BASE_COSTS = (10.0, 20.0, 30.0)
MIN_TRAIN = 100
MIN_VALIDATION = 100
FROZEN_PER_HORIZON = 10

def grouped_stats(samples: list[dict[str, Any]], direction: int, costs: tuple[float, ...]) -> dict[str, Any]:
    return {str(int(cost)): stats(samples, direction, cost) for cost in costs}

def select_frozen(train, validation):
    """Select direction from train and candidates from validation only."""
    ranked = []
    for candidate in make_candidates(train):
        tr = [s for s in train if match(s, candidate)]
        va = [s for s in validation if match(s, candidate)]
        if len(tr) < MIN_TRAIN or len(va) < MIN_VALIDATION:
            continue
        direction = 1 if statistics.fmean(float(s["y"]) for s in tr) >= 0 else -1
        tr10 = stats(tr, direction, 10.0)
        va10 = stats(va, direction, 10.0)
        if tr10["mean_net_bps"] <= 0 or va10["mean_net_bps"] <= 0:
            continue
        ranked.append({
            "description": candidate["description"],
            "conditions": candidate["conditions"],
            "direction": "LONG" if direction == 1 else "SHORT",
            "direction_value": direction,
            "train": grouped_stats(tr, direction, BASE_COSTS),
            "validation": grouped_stats(va, direction, BASE_COSTS),
            "_validation_rank": va10["mean_net_bps"],
        })
    ranked.sort(key=lambda x: (x["_validation_rank"], x["validation"]["10"]["n"]), reverse=True)
    frozen = ranked[:FROZEN_PER_HORIZON]
    for i, item in enumerate(frozen, 1):
        item["validation_rank"] = i
        item.pop("_validation_rank", None)
    return frozen

def evaluate_frozen(candidate, test):
    direction = candidate["direction_value"]
    matched = [s for s in test if match(s, candidate)]
    by_symbol = defaultdict(list)
    by_year = defaultdict(list)
    for sample in matched:
        by_symbol[sample["symbol"]].append(sample)
        by_year[sample["sample_date"][:4]].append(sample)
    return {
        "test_overall": grouped_stats(matched, direction, BASE_COSTS),
        "test_by_instrument": {
            symbol: grouped_stats(rows, direction, BASE_COSTS)
            for symbol, rows in sorted(by_symbol.items())
        },
        "test_by_sample_year": {
            year: grouped_stats(rows, direction, BASE_COSTS)
            for year, rows in sorted(by_year.items())
        },
        "test_instruments_count": len(by_symbol),
        "test_years_count": len(by_year),
        "test_samples_are_overlapping_forward_horizon_events": True,
    }

def run(data_dir: Path, calendar_path: Path, out_dir: Path):
    histories, coverage = load_data(data_dir, calendar_path)
    calendar = json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"] = bool(calendar.get("coverage_complete", False))
    coverage["unmapped_calendar_dates"] = calendar.get("unmapped_calendar_dates", 0)
    reports = []
    for horizon in HORIZONS:
        samples = [s for symbol, rows in histories.items() for s in make_samples(rows, symbol, horizon)]
        parts = split_samples(samples)
        train, validation, test = (parts[k] for k in ("train", "validation", "test"))
        frozen = select_frozen(train, validation)
        candidates = []
        for item in frozen:
            result = {**item, **evaluate_frozen(item, test)}
            result.pop("direction_value", None)
            candidates.append(result)
        reports.append({
            "horizon_sessions": horizon,
            "sample_counts": {"train": len(train), "validation": len(validation), "test": len(test)},
            "frozen_candidate_count": len(candidates),
            "selection_rule": (
                f"Top {FROZEN_PER_HORIZON} by validation net expectancy at 10 bps; "
                f"train n>={MIN_TRAIN}, validation n>={MIN_VALIDATION}, "
                "both train and validation net expectancy positive at 10 bps."
            ),
            "candidates": candidates,
        })
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "run_date": date.today().isoformat(),
        "module": "Frozen Pattern Robustness Audit v1",
        "read_only": True, "live_trading": False, "broker_access": False,
        "data_source": "existing persisted MOEX daily candle snapshot; no candle download",
        "universe": coverage,
        "cost_stress_round_trip_bps": list(BASE_COSTS),
        "selection_policy": "Candidate conditions and direction are frozen using train/validation only; test is not used to select, rank, or modify candidates.",
        "year_policy": "Year groups use sample_date; only 2026 belongs to the designated test split. Earlier year slices are descriptive in-sample/validation diagnostics, not independent out-of-sample proof.",
        "horizons": reports,
        "interpretation_warnings": [
            "Each observation is a forward close-to-close return over the selected horizon. Signals overlap in time and are not a portfolio backtest.",
            "Mean net bps is event-level expectancy, not CAGR, account return, or achievable portfolio profit.",
            "Per-instrument and per-year groups can be small; inspect sample counts before interpreting results.",
            "The 2026 test is partial and is used only after candidate freezing; extensive prior discovery still creates research-selection risk.",
            "Costs are flat assumptions, not verified ticker-specific fees, slippage, financing, taxes, or short-borrow costs.",
            "Equities only; no futures were included. Calendar mapping is incomplete and survivorship bias may remain.",
            "No verified dividends/corporate actions. No live trading, broker connection, or orders."
        ],
    }
    path = out_dir / "market_pattern_robustness_report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({
        "instruments": coverage["instruments"],
        "frozen_candidates": {str(x["horizon_sessions"]): x["frozen_candidate_count"] for x in reports},
        "test_positive_at_30bps": {
            str(x["horizon_sessions"]): sum(
                c["test_overall"]["30"].get("n", 0) >= 100 and
                c["test_overall"]["30"].get("mean_net_bps", 0) > 0
                for c in x["candidates"]
            ) for x in reports
        },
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
