#!/usr/bin/env python3
"""Discover conditional OHLCV event patterns; research only, no execution."""
from __future__ import annotations
import argparse, itertools, json, statistics
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.price_prediction_engine import HORIZONS, load_data, make_samples, split_samples
except ModuleNotFoundError:
    from price_prediction_engine import HORIZONS, load_data, make_samples, split_samples

FEATURES = (
    "return_1", "return_3", "return_5", "return_10", "return_20",
    "body_pct", "close_location", "upper_wick_pct", "lower_wick_pct",
    "range_pct", "gap_pct", "volatility_5", "volatility_20",
    "distance_high_5", "distance_high_20", "distance_low_5",
    "distance_low_20", "volume_ratio_20",
)

def quantile(values: list[float], q: float) -> float:
    return float(statistics.quantiles(values, n=100, method="inclusive")[int(q)-1])

def condition_value(sample: dict[str, Any], feature: str, side: str, threshold: float) -> bool:
    value = float(sample["x"][feature])
    return value <= threshold if side == "low" else value >= threshold

def stats(samples: list[dict[str, Any]], direction: int, cost_bps: float) -> dict[str, Any]:
    if not samples:
        return {"n": 0}
    raw = [float(s["y"]) * direction for s in samples]
    net = [v - cost_bps / 10000 for v in raw]
    return {
        "n": len(samples),
        "mean_net_bps": statistics.fmean(net) * 10000,
        "median_gross_bps": statistics.median(raw) * 10000,
        "win_rate_net_pct": statistics.fmean(v > 0 for v in net) * 100,
        "profit_factor_net": (
            sum(v for v in net if v > 0) / abs(sum(v for v in net if v < 0))
            if any(v < 0 for v in net) else None
        ),
    }

def make_candidates(train: list[dict[str, Any]], max_pair_features: int = 12):
    thresholds = {}
    for feature in FEATURES:
        vals = [float(s["x"][feature]) for s in train]
        thresholds[feature] = {"low": quantile(vals, 20), "high": quantile(vals, 80)}
    candidates = []
    # Single-event patterns.
    for feature in FEATURES:
        for side in ("low", "high"):
            threshold = thresholds[feature][side]
            candidates.append({
                "conditions": [(feature, side, threshold)],
                "description": f"{feature} {side} q20/q80",
            })
    # Interactions: pair features chosen without looking at validation/test.
    pair_features = list(FEATURES[:max_pair_features])
    for f1, f2 in itertools.combinations(pair_features, 2):
        for s1, s2 in itertools.product(("low", "high"), repeat=2):
            candidates.append({
                "conditions": [(f1, s1, thresholds[f1][s1]), (f2, s2, thresholds[f2][s2])],
                "description": f"{f1} {s1} AND {f2} {s2}",
            })
    return candidates

def match(sample, candidate):
    return all(condition_value(sample, f, side, threshold)
               for f, side, threshold in candidate["conditions"])

def evaluate(train, validation, test, cost_bps: float):
    candidates = make_candidates(train)
    evaluated = []
    for candidate in candidates:
        tr = [s for s in train if match(s, candidate)]
        if len(tr) < 100:
            continue
        direction = 1 if statistics.fmean(float(s["y"]) for s in tr) >= 0 else -1
        va = [s for s in validation if match(s, candidate)]
        te = [s for s in test if match(s, candidate)]
        if len(va) < 30:
            continue
        evaluated.append({
            **candidate, "direction": "LONG" if direction == 1 else "SHORT",
            "train": stats(tr, direction, cost_bps),
            "validation": stats(va, direction, cost_bps),
            "test_diagnostic_only": stats(te, direction, cost_bps),
        })
    # Rank by validation net expectancy with a minimum sample requirement.
    evaluated.sort(key=lambda x: (
        x["validation"]["mean_net_bps"],
        x["validation"]["win_rate_net_pct"],
        x["validation"]["n"],
    ), reverse=True)
    return evaluated

def run(data_dir: Path, calendar_path: Path, out_dir: Path, cost_bps: float = 10.0):
    histories, coverage = load_data(data_dir, calendar_path)
    reports = []
    for horizon in HORIZONS:
        samples = [s for symbol, rows in histories.items()
                   for s in make_samples(rows, symbol, horizon)]
        parts = split_samples(samples)
        train, validation, test = (parts[k] for k in ("train", "validation", "test"))
        patterns = evaluate(train, validation, test, cost_bps)
        reports.append({
            "horizon_sessions": horizon,
            "samples": {"train": len(train), "validation": len(validation), "test": len(test)},
            "candidate_patterns_after_minimum_sample_filter": len(patterns),
            "top_validation_patterns": patterns[:30],
            "test_is_diagnostic_only": True,
        })
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "run_date": date.today().isoformat(),
        "module": "OHLCV Conditional Market Pattern Discovery v1",
        "read_only": True, "live_trading": False, "broker_access": False,
        "data_source": "existing persisted MOEX daily candle snapshot; no candle download",
        "universe": coverage,
        "cost_assumption_round_trip_bps": cost_bps,
        "method": "Train-only q20/q80 thresholds; single-feature events and pairwise interactions; direction fixed from training mean; rank by validation net expectancy; untouched test shown only as diagnostic.",
        "features": list(FEATURES),
        "split_policy": {
            "train": "sample and target dates <= 2024-12-31",
            "validation": "sample and target dates within 2025",
            "test": "sample dates from 2026-01-01; test not used for selection",
            "purging": "inherited chronological split with target-boundary purging",
        },
        "horizons": reports,
        "limitations": [
            "Pattern mining tests many hypotheses; top validation results are exposed to multiple-testing bias.",
            "A pattern is not accepted unless it remains positive on independent test and survives later robustness checks.",
            "10 bps round-trip is a research assumption, not a verified instrument-specific fee schedule.",
            "No verified dividends/corporate actions, market impact, taxes, financing or short borrow.",
            "Calendar mapping is incomplete and universe may have survivorship bias.",
            "Research only; no broker connection or orders.",
        ],
    }
    (out_dir / "market_pattern_discovery_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({
        "instruments": coverage["instruments"],
        "top_validation": {
            str(r["horizon_sessions"]): [
                {"pattern": p["description"], "side": p["direction"],
                 "validation_net_bps": round(p["validation"]["mean_net_bps"], 2),
                 "test_net_bps": round(p["test_diagnostic_only"].get("mean_net_bps", 0), 2),
                 "test_n": p["test_diagnostic_only"].get("n", 0)}
                for p in r["top_validation_patterns"][:5]
            ] for r in reports
        }
    }, ensure_ascii=False))
    return report

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="reports/multi_timeframe_candles")
    parser.add_argument("--calendar", default="reports/moex_stock_calendar.json")
    parser.add_argument("--output-dir", default="reports")
    parser.add_argument("--cost-bps", type=float, default=10.0)
    args = parser.parse_args()
    run(Path(args.data_dir), Path(args.calendar), Path(args.output_dir), args.cost_bps)

if __name__ == "__main__":
    main()
