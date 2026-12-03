#!/usr/bin/env python3
"""Compare exit policies on the persisted MOEX candle archive; research only."""
from __future__ import annotations
import argparse, csv, json, math, statistics
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from multi_timeframe_strategy_research import (
    HORIZONS, TIMEFRAMES, COST_PER_UNIT, load_calendar, read_rows,
    merge_daily_sessions, sma_signals, metrics,
)

ATR_PERIOD = 14
EXIT_POLICIES = ("signal_reverse", "atr_trailing_2x", "atr_bracket_2x3x")


def atr_values(rows: list[dict[str, Any]]) -> list[float | None]:
    tr = []
    for i, row in enumerate(rows):
        if i == 0:
            tr.append(row["high"] - row["low"])
        else:
            prev = rows[i - 1]["close"]
            tr.append(max(row["high"] - row["low"],
                          abs(row["high"] - prev), abs(row["low"] - prev)))
    out: list[float | None] = [None] * len(rows)
    for i in range(ATR_PERIOD - 1, len(rows)):
        out[i] = statistics.fmean(tr[i - ATR_PERIOD + 1:i + 1])
    return out


def simulate(rows: list[dict[str, Any]], signals: list[int], atr: list[float | None],
             direction: str, policy: str) -> dict[str, Any] | None:
    """Open-to-open returns; stops use only prior-bar ATR and current-bar OHLC."""
    n = len(rows)
    start, end = max(n // 2, 1), n - 2
    if end - start < 30:
        return None
    edges = [start + (end - start) * j // 3 for j in range(4)]
    all_returns: list[float] = []
    turnover = 0.0
    changes = 0
    first = last = None
    for fold in range(3):
        lo, hi = edges[fold], edges[fold + 1]
        if hi - lo < 5:
            continue
        pos = 0
        entry = stop = target = extreme = None
        previous_close = None
        for i in range(lo, hi):
            bar = rows[i]
            desired_raw = signals[i - 1]
            desired = desired_raw if direction == "LONG_SHORT" else (
                max(desired_raw, 0) if direction == "LONG" else min(desired_raw, 0))
            op, high, low = bar["open"], bar["high"], bar["low"]
            old_pos = pos
            pnl = 0.0

            # Execute signal-driven exit/reversal at this bar's open.
            if pos and policy == "signal_reverse" and desired != pos:
                pos = 0
                stop = target = entry = extreme = None
            elif pos and desired != pos and desired != 0:
                pos = 0
                stop = target = entry = extreme = None

            # Stops carried from the previous close; gaps execute at the open.
            if pos and policy != "signal_reverse" and stop is not None:
                if (pos > 0 and op <= stop) or (pos < 0 and op >= stop):
                    pnl += pos * (op / entry - 1.0)
                    pos = 0
                    stop = target = entry = extreme = None
                elif target is not None and ((pos > 0 and op >= target) or (pos < 0 and op <= target)):
                    pnl += pos * (op / entry - 1.0)
                    pos = 0
                    stop = target = entry = extreme = None

            # Enter at this bar's open only when flat and signal is non-zero.
            if pos == 0 and desired != 0:
                pos = desired
                entry = op
                a = atr[i - 1] if i > 0 else None
                if policy != "signal_reverse" and a and math.isfinite(a) and a > 0:
                    stop = op - pos * 2.0 * a
                    target = (op + pos * 3.0 * a) if policy == "atr_bracket_2x3x" else None
                    extreme = op
                else:
                    stop = target = extreme = None

            # Intrabar stop/target check. If both are touched, assume stop first.
            exited_intrabar = False
            if pos and policy != "signal_reverse" and stop is not None:
                hit_stop = (pos > 0 and low <= stop) or (pos < 0 and high >= stop)
                hit_target = target is not None and ((pos > 0 and high >= target) or (pos < 0 and low <= target))
                if hit_stop:
                    exit_price = min(op, stop) if pos > 0 else max(op, stop)
                    pnl += pos * (exit_price / op - 1.0)
                    pos = 0
                    stop = target = entry = extreme = None
                    exited_intrabar = True
                elif hit_target:
                    pnl += pos * (target / op - 1.0)
                    pos = 0
                    stop = target = entry = extreme = None
                    exited_intrabar = True

            # Mark an open position to next bar's open; this is the bar's return.
            if pos:
                next_open = rows[i + 1]["open"]
                pnl += pos * (next_open / op - 1.0)
                if policy == "atr_trailing_2x":
                    a = atr[i] if i < len(atr) else None
                    if a and math.isfinite(a) and a > 0 and extreme is not None:
                        extreme = max(extreme, high) if pos > 0 else min(extreme, low)
                        candidate = extreme - pos * 2.0 * a
                        stop = max(stop, candidate) if pos > 0 and stop is not None else (
                            min(stop, candidate) if pos < 0 and stop is not None else candidate)
            # Charge for changes at this bar's open and any intrabar close.
            new_pos = pos
            change = abs(new_pos - old_pos)
            if change:
                pnl -= COST_PER_UNIT * change
                turnover += change
                changes += 1
            if exited_intrabar:
                # The position opened and closed within this bar: charge both sides.
                pnl -= COST_PER_UNIT * (1 if old_pos == 0 else 0)
                if old_pos == 0:
                    turnover += 1
                    changes += 1
            all_returns.append(pnl)
            if first is None:
                first = bar["begin"]
            last = rows[i + 1]["begin"]
        # Each OOS fold starts flat; no positions are carried across folds.
    if not all_returns or first is None or last is None:
        return None
    d0, d1 = date.fromisoformat(first[:10]), date.fromisoformat(last[:10])
    elapsed = max((d1 - d0).days / 365.25, 1 / 365.25)
    result = metrics(all_returns, turnover, changes, elapsed)
    result.update({"walk_forward_folds": 3, "oos_from": first, "oos_till": last})
    return result


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", default="reports/multi_timeframe_candles")
    p.add_argument("--probe", default="reports/multi_timeframe_data_probe.json")
    p.add_argument("--calendar", default="reports/moex_stock_calendar.json")
    p.add_argument("--audit", default="reports/multi_timeframe_data_audit.json")
    p.add_argument("--output-dir", default="reports")
    a = p.parse_args()
    probe = json.loads(Path(a.probe).read_text(encoding="utf-8"))
    audit = json.loads(Path(a.audit).read_text(encoding="utf-8"))
    calendar_doc = json.loads(Path(a.calendar).read_text(encoding="utf-8"))
    mapping = load_calendar(Path(a.calendar))
    audit_map = {x["symbol"]: x for x in audit.get("instruments", [])}
    results, excluded = [], Counter()
    for instrument in probe.get("instruments", []):
        symbol = instrument["symbol"]
        if audit_map.get(symbol, {}).get("status") != "ok":
            excluded["audit_not_ok"] += 1
            continue
        daily_raw, dm = read_rows(Path(a.data_dir) / f"{symbol}_daily.csv", mapping)
        hourly, hm = read_rows(Path(a.data_dir) / f"{symbol}_hourly.csv", mapping)
        if dm["invalid"] or hm["invalid"]:
            excluded["invalid_ohlcv"] += 1
            continue
        daily = merge_daily_sessions(daily_raw)
        if len(daily) < 100 or len(hourly) < 500:
            excluded["insufficient_rows"] += 1
            continue
        latest = min(date.fromisoformat(daily[-1]["date"]), date.fromisoformat(hourly[-1]["date"]))
        for timeframe, series in (("daily", daily), ("hourly", hourly)):
            fast, slow = TIMEFRAMES[timeframe]
            all_signals, all_atr = sma_signals(series, fast, slow), atr_values(series)
            for horizon, days in HORIZONS.items():
                cutoff = latest - timedelta(days=days)
                start = next((i for i, x in enumerate(series)
                              if date.fromisoformat(x["date"]) >= cutoff), None)
                if start is None or len(series) - start < slow + 60:
                    excluded[f"{timeframe}_{horizon}_history_too_short"] += 1
                    continue
                sample, signals, atr = series[start:], all_signals[start:], all_atr[start:]
                for direction in ("LONG", "SHORT", "LONG_SHORT"):
                    for policy in EXIT_POLICIES:
                        m = simulate(sample, signals, atr, direction, policy)
                        if m:
                            results.append({"symbol": symbol, "timeframe": timeframe,
                                "horizon": horizon, "direction": direction, "exit_policy": policy,
                                "fast_sma_bars": fast, "slow_sma_bars": slow,
                                "stop_atr": 2.0 if policy != "signal_reverse" else None,
                                "target_atr": 3.0 if policy == "atr_bracket_2x3x" else None,
                                "one_way_cost_pct": COST_PER_UNIT * 100.0, **m})
    expected = len(probe.get("instruments", []))
    passed = len({r["symbol"] for r in results})
    if passed < max(1, math.ceil(expected * 0.8)):
        raise SystemExit(f"Only {passed}/{expected} instruments produced exit results; minimum is 80%.")
    groups = {}
    for r in results:
        groups.setdefault((r["timeframe"], r["horizon"], r["direction"], r["exit_policy"]), []).append(r)
    summary = []
    for (tf, horizon, direction, policy), group in sorted(groups.items()):
        ret = [x["total_return_pct"] for x in group]
        summary.append({"timeframe": tf, "horizon": horizon, "direction": direction,
            "exit_policy": policy, "instruments": len(group),
            "positive_instruments": sum(x > 0 for x in ret),
            "median_return_pct": statistics.median(ret),
            "median_cagr_pct": statistics.median(x["cagr_pct"] for x in group if x["cagr_pct"] is not None),
            "median_max_drawdown_pct": statistics.median(x["max_drawdown_pct"] for x in group),
            "median_sharpe": statistics.median(x["sharpe"] for x in group if x["sharpe"] is not None),
            "median_position_changes": statistics.median(x["position_changes"] for x in group)})
    report = {"run_date": date.today().isoformat(), "read_only": True, "live_trading": False,
        "source": "persisted MOEX ISS candles; partially available official MOEX calendar",
        "calendar_coverage_complete": bool(calendar_doc.get("coverage_complete", False)),
        "calendar_unmapped_dates": calendar_doc.get("unmapped_calendar_dates", 0),
        "calendar_policy": "weekday source-date fallback; unmapped weekend rows excluded; provisional session alignment",
        "entry": "same SMA 20/50 daily or 130/325 hourly signal; prior close, next open",
        "exits": {"signal_reverse": "close/reverse on opposite or flat SMA signal at next open",
                  "atr_trailing_2x": "2x ATR(14) trailing stop; ATR updated from completed bar",
                  "atr_bracket_2x3x": "fixed 2x ATR(14) stop and 3x ATR(14) target"},
        "execution": "next-bar open entries; OHLC intrabar stop checks; if stop and target both touched, stop is assumed first; 10bp per unit position change",
        "walk_forward": "first half warm-up; second half in three sequential OOS folds; fixed parameters",
        "instrument_count": passed, "excluded": dict(excluded), "summary": summary,
        "instrument_results": results,
        "limitations": ["Independent instrument results, not a portfolio simulation.",
          "Provisional calendar alignment; not fully session-normalized.",
          "ATR stop fills are approximated from OHLC bars; intrabar path is unknown.",
          "Corporate actions/dividends, borrow constraints, market impact and instrument-specific fees are not modeled.",
          "The 2x/3x ATR settings are controlled test values, not optimized or validated for live use.",
          "Bounded M1-eligible sample, not the full MOEX universe."]}
    out = Path(a.output_dir); out.mkdir(parents=True, exist_ok=True)
    (out / "multi_timeframe_exit_research.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for filename, rows in (("multi_timeframe_exit_research.csv", results),
                           ("multi_timeframe_exit_summary.csv", summary)):
        with (out / filename).open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["timeframe"]); w.writeheader(); w.writerows(rows)
    print(json.dumps({"instruments": passed, "result_rows": len(results),
                      "summary_rows": len(summary), "excluded": dict(excluded)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
