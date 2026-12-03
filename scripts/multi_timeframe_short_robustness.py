#!/usr/bin/env python3
"""Robustness test for the fixed hourly SHORT SMA strategy; research only."""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from multi_timeframe_strategy_research import (
    COST_PER_UNIT, TIMEFRAMES, load_calendar, read_rows, metrics, sma_signals,
)


def add_months(day: date, months: int) -> date:
    month0 = day.month - 1 + months
    year = day.year + month0 // 12
    month = month0 % 12 + 1
    return date(year, month, min(day.day, 28))


def period_windows(first: date, last: date) -> list[dict[str, str]]:
    windows: list[dict[str, str]] = []
    # Full calendar years provide easily interpretable independent slices.
    for year in range(max(first.year, 2022), last.year + 1):
        lo, hi = date(year, 1, 1), date(year + 1, 1, 1)
        if hi > first and lo <= last:
            windows.append({"kind": "calendar_year", "period": str(year),
                            "start": lo.isoformat(), "end": min(hi, last + timedelta(days=1)).isoformat()})
    # Rolling 12-month windows, stepped by six months, reveal regime sensitivity.
    lo = date(max(first.year, 2022), 1, 1)
    while lo + timedelta(days=365) <= last + timedelta(days=1):
        hi = lo + timedelta(days=365)
        windows.append({"kind": "rolling_12m", "period": lo.strftime("%Y-%m"),
                        "start": lo.isoformat(), "end": hi.isoformat()})
        lo = add_months(lo, 6)
    return windows


def evaluate_window(rows: list[dict[str, Any]], signals: list[int],
                    start: date, end_exclusive: date) -> dict[str, Any] | None:
    values: list[float] = []
    turnover = 0.0
    changes = 0
    previous = 0
    first_stamp = last_stamp = None
    for i in range(1, len(rows) - 1):
        day = date.fromisoformat(rows[i]["date"])
        next_day = date.fromisoformat(rows[i + 1]["date"])
        if day < start or day >= end_exclusive or next_day >= end_exclusive:
            continue
        # The signal is known at the previous completed hourly candle.
        raw = signals[i - 1]
        position = min(raw, 0)  # SHORT only; bullish/neutral signal means flat.
        change = abs(position - previous)
        bar_return = rows[i + 1]["open"] / rows[i]["open"] - 1.0
        values.append(position * bar_return - COST_PER_UNIT * change)
        turnover += change
        changes += int(change > 0)
        previous = position
        if first_stamp is None:
            first_stamp = rows[i]["begin"]
        last_stamp = rows[i + 1]["begin"]
    if len(values) < 50 or first_stamp is None or last_stamp is None:
        return None
    d0, d1 = date.fromisoformat(first_stamp[:10]), date.fromisoformat(last_stamp[:10])
    elapsed = max((d1 - d0).days / 365.25, 1.0 / 365.25)
    result = metrics(values, turnover, changes, elapsed)
    result.update({"observations": len(values), "oos_from": first_stamp, "oos_till": last_stamp})
    return result


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", default="reports/multi_timeframe_candles")
    p.add_argument("--probe", default="reports/multi_timeframe_data_probe.json")
    p.add_argument("--calendar", default="reports/moex_stock_calendar.json")
    p.add_argument("--audit", default="reports/multi_timeframe_data_audit.json")
    p.add_argument("--output-dir", default="reports")
    args = p.parse_args()

    probe = json.loads(Path(args.probe).read_text(encoding="utf-8"))
    audit = json.loads(Path(args.audit).read_text(encoding="utf-8"))
    calendar_doc = json.loads(Path(args.calendar).read_text(encoding="utf-8"))
    mapping = load_calendar(Path(args.calendar))
    audit_map = {x["symbol"]: x for x in audit.get("instruments", [])}
    fast, slow = TIMEFRAMES["hourly"]
    instrument_rows: list[dict[str, Any]] = []
    excluded: Counter[str] = Counter()
    coverage: set[str] = set()

    for instrument in probe.get("instruments", []):
        symbol = instrument["symbol"]
        if audit_map.get(symbol, {}).get("status") != "ok":
            excluded["audit_not_ok"] += 1
            continue
        rows, audit_counts = read_rows(Path(args.data_dir) / f"{symbol}_hourly.csv", mapping)
        if audit_counts["invalid"]:
            excluded["invalid_ohlcv"] += 1
            continue
        if len(rows) < slow + 100:
            excluded["insufficient_hourly_history"] += 1
            continue
        coverage.add(symbol)
        signals = sma_signals(rows, fast, slow)
        first = date.fromisoformat(rows[0]["date"])
        last = date.fromisoformat(rows[-1]["date"])
        for window in period_windows(first, last):
            result = evaluate_window(rows, signals, date.fromisoformat(window["start"]),
                                     date.fromisoformat(window["end"]))
            if result is None:
                excluded[f"{window['kind']}_too_few_bars"] += 1
                continue
            instrument_rows.append({
                "symbol": symbol, "timeframe": "hourly", "direction": "SHORT",
                "strategy": "SMA130/325; prior-close signal; next-open entry; signal-reverse exit",
                "period_kind": window["kind"], "period": window["period"],
                "period_start": window["start"], "period_end_exclusive": window["end"],
                "fast_sma_bars": fast, "slow_sma_bars": slow,
                "one_way_cost_pct": COST_PER_UNIT * 100.0, **result,
            })

    expected = len(probe.get("instruments", []))
    minimum = max(1, math.ceil(expected * 0.8))
    if len(coverage) < minimum:
        raise SystemExit(f"Only {len(coverage)}/{expected} instruments passed; minimum is {minimum}.")

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in instrument_rows:
        groups.setdefault((row["period_kind"], row["period"]), []).append(row)
    summary = []
    for (kind, period), group in sorted(groups.items(), key=lambda x: (x[0][0], x[0][1])):
        returns = [x["total_return_pct"] for x in group]
        summary.append({
            "period_kind": kind, "period": period, "instruments": len(group),
            "positive_instruments": sum(x > 0 for x in returns),
            "positive_share_pct": sum(x > 0 for x in returns) / len(returns) * 100.0,
            "median_return_pct": statistics.median(returns),
            "mean_return_pct": statistics.fmean(returns),
            "worst_instrument_return_pct": min(returns),
            "median_max_drawdown_pct": statistics.median(x["max_drawdown_pct"] for x in group),
            "median_sharpe": statistics.median(x["sharpe"] for x in group if x["sharpe"] is not None),
            "median_position_changes": statistics.median(x["position_changes"] for x in group),
        })

    report = {
        "run_date": date.today().isoformat(), "read_only": True, "live_trading": False,
        "broker_access": False, "source": "persisted MOEX ISS hourly candles",
        "instrument_count": len(coverage), "expected_instruments": expected,
        "calendar_coverage_complete": bool(calendar_doc.get("coverage_complete", False)),
        "calendar_unmapped_dates": calendar_doc.get("unmapped_calendar_dates", 0),
        "calendar_policy": "official mapped dates; unmapped weekdays retain source date; unmapped weekends excluded; provisional alignment",
        "fixed_strategy": {
            "timeframe": "hourly", "direction": "SHORT only", "fast_sma_bars": fast,
            "slow_sma_bars": slow, "signal": "SMA130 below SMA325 at prior completed bar close",
            "entry": "next bar open", "exit": "next bar open when signal becomes neutral or bullish",
            "cost": "10 bp per unit absolute position change",
            "parameter_optimization": False,
        },
        "method": "Independent calendar-year slices plus rolling 12-month windows stepped by six months; no parameter tuning; each slice starts flat; signal warm-up uses prior available history.",
        "summary": summary, "instrument_results": instrument_rows,
        "excluded": dict(excluded),
        "limitations": [
            "Independent instrument tests, not a portfolio simulation.",
            "Calendar alignment is provisional because the historical official calendar is incomplete.",
            "The sample is bounded to the current M1-eligible universe, not all MOEX instruments.",
            "Corporate actions/dividends, borrow constraints, market impact and instrument-specific fees are not modeled.",
            "Each period starts flat; results do not include cross-period open positions.",
            "Rolling windows overlap and are not statistically independent.",
        ],
    }
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "multi_timeframe_short_robustness.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for filename, rows_out in (
        ("multi_timeframe_short_robustness.csv", instrument_rows),
        ("multi_timeframe_short_robustness_summary.csv", summary),
    ):
        with (out / filename).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows_out[0]) if rows_out else ["period"])
            writer.writeheader()
            writer.writerows(rows_out)
    print(json.dumps({"instruments": len(coverage), "instrument_period_rows": len(instrument_rows),
                      "period_summaries": len(summary), "excluded": dict(excluded)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
