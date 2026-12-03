#!/usr/bin/env python3
"""Preregistered OHLCV event study for recurring MOEX price behavior.

Signals are defined from completed bars and trailing history only. Entry is
the next session open; exit is the close after 1/3/5/10 sessions. This is an
event study, not a portfolio backtest and not a live trading component.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.price_prediction_engine import load_data
except ModuleNotFoundError:
    from price_prediction_engine import load_data

HORIZONS = (1, 3, 5, 10)
COSTS_BPS_PER_SIDE = (5, 10, 20)
TRAIN_END = "2024-12-31"
VAL_START, VAL_END = "2025-01-01", "2025-12-31"
TEST_START = "2026-01-01"

# Event definitions are fixed before results are observed. direction is the
# hypothesized trade direction (+1 LONG, -1 SHORT), not fitted from outcomes.
EVENTS = (
    "close_near_high", "close_near_low",
    "large_bull_body", "large_bear_body",
    "inside_bar", "bullish_outside_rejection", "bearish_outside_rejection",
    "gap_up_continuation", "gap_down_continuation",
    "gap_up_fade", "gap_down_fade",
    "volume_shock_up", "volume_shock_down",
    "three_bar_up_exhaustion", "three_bar_down_exhaustion",
)


def event_at(rows: list[dict[str, Any]], i: int) -> list[tuple[str, int]]:
    if i < 21:
        return []
    bar, prev = rows[i], rows[i - 1]
    o, h, low, c = (float(bar[k]) for k in ("open", "high", "low", "close"))
    prev_close = float(prev["close"])
    span = max(h - low, 1e-12)
    location = (c - low) / span
    body = (c - o) / prev_close
    gap = o / prev_close - 1.0
    prior = rows[i - 20:i]
    prior_abs_bodies = [abs(float(x["close"]) - float(x["open"])) /
                        float(rows[j - 1]["close"])
                        for j, x in enumerate(prior, start=i - 20)]
    median_body = statistics.median(prior_abs_bodies)
    prior_volumes = [max(float(x.get("volume", 0)), 0) for x in prior]
    median_volume = statistics.median(prior_volumes)
    out: list[tuple[str, int]] = []

    if location >= 0.90:
        out.append(("close_near_high", 1))
    if location <= 0.10:
        out.append(("close_near_low", -1))
    if median_body > 0 and abs(body) >= 1.8 * median_body:
        out.append(("large_bull_body" if body > 0 else "large_bear_body",
                    1 if body > 0 else -1))
    if h < float(prev["high"]) and low > float(prev["low"]):
        out.append(("inside_bar", 1 if c >= o else -1))
    if h > float(prev["high"]) and low < float(prev["low"]):
        if location >= 0.75:
            out.append(("bullish_outside_rejection", 1))
        elif location <= 0.25:
            out.append(("bearish_outside_rejection", -1))
    if gap >= 0.01 and c >= o:
        out.append(("gap_up_continuation", 1))
    if gap <= -0.01 and c <= o:
        out.append(("gap_down_continuation", -1))
    if gap >= 0.01 and c < o:
        out.append(("gap_up_fade", -1))
    if gap <= -0.01 and c > o:
        out.append(("gap_down_fade", 1))
    volume = max(float(bar.get("volume", 0)), 0)
    if median_volume > 0 and volume >= 2.0 * median_volume:
        if c > o:
            out.append(("volume_shock_up", 1))
        elif c < o:
            out.append(("volume_shock_down", -1))
    closes = [float(x["close"]) for x in rows[i - 3:i + 1]]
    if all(closes[k] > closes[k - 1] for k in range(1, 4)) and c < o:
        out.append(("three_bar_up_exhaustion", -1))
    if all(closes[k] < closes[k - 1] for k in range(1, 4)) and c > o:
        out.append(("three_bar_down_exhaustion", 1))
    return out


def split_for(sample_date: str, target_date: str) -> str | None:
    if sample_date <= TRAIN_END and target_date <= TRAIN_END:
        return "train"
    if VAL_START <= sample_date <= VAL_END and target_date <= VAL_END:
        return "validation"
    if sample_date >= TEST_START:
        return "untouched_test"
    return None


def summarize(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"trades": 0, "mean_net_pct": None, "median_net_pct": None,
                "win_rate_pct": None, "profit_factor": None}
    wins = [x for x in values if x > 0]
    losses = [-x for x in values if x < 0]
    gross_loss = sum(losses)
    return {
        "trades": len(values),
        "mean_net_pct": statistics.fmean(values) * 100,
        "median_net_pct": statistics.median(values) * 100,
        "win_rate_pct": len(wins) / len(values) * 100,
        "profit_factor": sum(wins) / gross_loss if gross_loss else None,
    }


def run(data_dir: Path, calendar_path: Path, out_dir: Path) -> dict[str, Any]:
    histories, coverage = load_data(data_dir, calendar_path)
    rows_out: list[dict[str, Any]] = []
    raw: dict[tuple[str, int, str, int], list[dict[str, Any]]] = defaultdict(list)

    for symbol, bars in histories.items():
        for i in range(21, len(bars) - max(HORIZONS)):
            events = event_at(bars, i)
            if not events:
                continue
            entry = float(bars[i + 1]["open"])
            if entry <= 0:
                continue
            for event_id, direction in events:
                for horizon in HORIZONS:
                    exit_bar = bars[i + horizon]
                    target_date = str(exit_bar["date"])
                    split = split_for(str(bars[i]["date"]), target_date)
                    if split is None:
                        continue
                    gross = direction * (float(exit_bar["close"]) / entry - 1.0)
                    raw[(event_id, horizon, split, direction)].append({
                        "symbol": symbol, "date": str(bars[i]["date"]),
                        "target_date": target_date, "gross": gross,
                    })

    for (event_id, horizon, split, direction), trades in sorted(raw.items()):
        symbols = sorted({x["symbol"] for x in trades})
        per_symbol_means = []
        for symbol in symbols:
            vals = [x["gross"] for x in trades if x["symbol"] == symbol]
            per_symbol_means.append(statistics.fmean(vals))
        for cost_side in COSTS_BPS_PER_SIDE:
            net = [x["gross"] - 2 * cost_side / 10000 for x in trades]
            stats = summarize(net)
            rows_out.append({
                "event": event_id, "horizon_sessions": horizon,
                "split": split, "direction": "LONG" if direction > 0 else "SHORT",
                "cost_bps_per_side": cost_side, "symbols": len(symbols),
                "positive_symbol_mean_pct": sum(x > 0 for x in per_symbol_means) /
                                            len(per_symbol_means) * 100 if per_symbol_means else None,
                **stats,
            })

    # Candidate screening uses validation only. Test rows are diagnostics and
    # are never used to rank or select event definitions.
    grouped: dict[tuple[str, int, int], dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in rows_out:
        grouped[(row["event"], row["horizon_sessions"], row["cost_bps_per_side"])][row["split"]] = row
    candidates = []
    for (event_id, horizon, cost), splits in sorted(grouped.items()):
        val = splits.get("validation", {})
        train = splits.get("train", {})
        test = splits.get("untouched_test", {})
        if val.get("trades", 0) < 100:
            continue
        candidates.append({
            "event": event_id, "horizon_sessions": horizon,
            "cost_bps_per_side": cost,
            "train_mean_net_pct": train.get("mean_net_pct"),
            "validation_mean_net_pct": val.get("mean_net_pct"),
            "validation_win_rate_pct": val.get("win_rate_pct"),
            "validation_trades": val.get("trades"),
            "validation_positive_symbol_mean_pct": val.get("positive_symbol_mean_pct"),
            "test_mean_net_pct_diagnostic_only": test.get("mean_net_pct"),
            "test_trades_diagnostic_only": test.get("trades", 0),
        })
    candidates.sort(key=lambda x: (
        x["validation_mean_net_pct"] if x["validation_mean_net_pct"] is not None else -1e9,
        x["validation_positive_symbol_mean_pct"] if x["validation_positive_symbol_mean_pct"] is not None else -1e9,
        x["validation_trades"] or 0,
    ), reverse=True)

    report = {
        "run_date": date.today().isoformat(),
        "module": "OHLCV recurring market-pattern event study v1",
        "read_only": True, "live_trading": False, "broker_access": False,
        "data_source": "existing persisted MOEX daily candle snapshot; no candle download",
        "coverage": coverage,
        "event_definitions": list(EVENTS),
        "execution": "event detected after completed daily close; enter next session open; exit at close after 1/3/5/10 sessions",
        "cost_sensitivity": "5, 10, 20 bps per side, deducted on entry and exit",
        "split_policy": {
            "train": "sample and target dates <= 2024-12-31",
            "validation": "sample and target dates within 2025",
            "untouched_test": "sample dates from 2026-01-01; test is diagnostic only",
            "purging": "events whose holding period crosses a split boundary are excluded",
            "selection": "rank candidates on validation net expectancy and breadth only; never rank on test",
        },
        "candidate_screen": candidates[:50],
        "results": rows_out,
        "limitations": [
            "Daily OHLC cannot resolve intraday stop ordering or exact execution quality.",
            "Calendar mapping and instrument coverage are incomplete; bounded universe may have survivorship bias.",
            "Corporate actions/dividends, taxes, financing, borrow availability and market impact are not modeled.",
            "Overlapping event trades are observations, not an executable portfolio; do not interpret mean expectancy as CAGR.",
            "Partial 2026 test is diagnostic only. A candidate needs a separate portfolio backtest and further robustness checks.",
        ],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pattern_event_study_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    with (out_dir / "pattern_event_study.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows_out[0]) if rows_out else ["event", "horizon_sessions"])
        writer.writeheader()
        writer.writerows(rows_out)
    print(json.dumps({"instruments": coverage["instruments"],
                      "event_result_rows": len(rows_out),
                      "validation_candidates": len(candidates)}, ensure_ascii=False))
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="reports/multi_timeframe_candles")
    parser.add_argument("--calendar", default="reports/moex_stock_calendar.json")
    parser.add_argument("--output-dir", default="reports")
    args = parser.parse_args()
    run(Path(args.data_dir), Path(args.calendar), Path(args.output_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
