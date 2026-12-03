#!/usr/bin/env python3
"""Read-only backtest of preregistered price-action hypotheses; no indicators or orders."""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.multi_timeframe_strategy_research import load_calendar, read_rows, merge_daily_sessions
except ModuleNotFoundError:
    from multi_timeframe_strategy_research import load_calendar, read_rows, merge_daily_sessions

TIME_EXIT = {
    "failed_range_breakout": 5, "range_expansion_breakout": 5,
    "opening_gap_fade": 2, "opening_gap_continuation": 2,
    "inside_bar_release": 5, "two_bar_swing_reversal": 3,
    "close_location_reversal": 3, "multi_bar_exhaustion": 3,
}
MIN_BARS = 80
COSTS_BPS_PER_SIDE = (5, 10, 20)


def signal_at(rows: list[dict[str, Any]], i: int, strategy: str, daily: bool) -> int:
    """Return +1/-1/0 using only bars through i (completed close)."""
    if i < 1:
        return 0
    cur, prev = rows[i], rows[i - 1]
    o, h, l, c = (float(cur[k]) for k in ("open", "high", "low", "close"))
    ph, pl, pc = (float(prev[k]) for k in ("high", "low", "close"))
    rng = max(h - l, 1e-12)

    if strategy in ("opening_gap_fade", "opening_gap_continuation"):
        if not daily or pc <= 0:
            return 0
        gap = o / pc - 1.0
        if strategy == "opening_gap_fade":
            if gap <= -0.01 and c > o:
                return 1
            if gap >= 0.01 and c < o:
                return -1
        else:
            if gap >= 0.01 and (h - c) / rng <= 0.20:
                return 1
            if gap <= -0.01 and (c - l) / rng <= 0.20:
                return -1
        return 0

    if strategy == "two_bar_swing_reversal":
        if l < pl and c > ph:
            return 1
        if h > ph and c < pl:
            return -1
        return 0

    if strategy == "close_location_reversal":
        prange = max(ph - pl, 1e-12)
        prior_close_location = (pc - pl) / prange
        if prior_close_location <= 0.10 and l < pl and c > pc:
            return 1
        if prior_close_location >= 0.90 and h > ph and c < pc:
            return -1
        return 0

    if strategy == "multi_bar_exhaustion":
        if i < 3 or float(rows[i - 3]["close"]) <= 0:
            return 0
        move = pc / float(rows[i - 3]["close"]) - 1.0
        if move <= -0.04 and c > ph:
            return 1
        if move >= 0.04 and c < pl:
            return -1
        return 0

    if strategy == "inside_bar_release":
        if i < 2:
            return 0
        mother, inside = rows[i - 2], rows[i - 1]
        if float(inside["high"]) < float(mother["high"]) and float(inside["low"]) > float(mother["low"]):
            if c > float(inside["high"]):
                return 1
            if c < float(inside["low"]):
                return -1
        return 0

    if strategy in ("failed_range_breakout", "range_expansion_breakout"):
        if i < 20:
            return 0
        prior = rows[i - 20:i]
        upper = max(float(x["high"]) for x in prior)
        lower = min(float(x["low"]) for x in prior)
        if strategy == "failed_range_breakout":
            if l < lower and c > lower:
                return 1
            if h > upper and c < upper:
                return -1
        else:
            ranges = sorted(float(x["high"]) - float(x["low"]) for x in prior)
            median_range = statistics.median(ranges)
            if rng > median_range and c > upper:
                return 1
            if rng > median_range and c < lower:
                return -1
    return 0


def exit_reason(rows: list[dict[str, Any]], signal_index: int, strategy: str,
                direction: int, stop: float, held: int) -> str | None:
    bar = rows[signal_index]
    close = float(bar["close"])
    if direction == 1 and close <= stop:
        return "structural_stop"
    if direction == -1 and close >= stop:
        return "structural_stop"
    if strategy == "failed_range_breakout" and signal_index >= 20:
        prior = rows[signal_index - 20:signal_index]
        target = max(float(x["high"]) for x in prior) if direction == 1 else min(float(x["low"]) for x in prior)
        if (direction == 1 and close >= target) or (direction == -1 and close <= target):
            return "opposite_range_boundary"
    if strategy == "inside_bar_release" and signal_index >= 2:
        mother = rows[signal_index - 2]
        if float(mother["low"]) <= close <= float(mother["high"]):
            return "back_inside_mother_range"
    if held >= TIME_EXIT[strategy]:
        return "time_exit"
    return None


def backtest(rows: list[dict[str, Any]], strategy: str, direction: str,
             start: int, end: int, side_cost_bps: float) -> dict[str, Any] | None:
    """One position at a time; close signal at bar i-1, execute at open i."""
    if end - start < MIN_BARS or start < 1:
        return None
    wanted = 1 if direction == "LONG" else -1
    position = 0
    entry_price = 0.0
    entry_index = -1
    stop = 0.0
    held = 0
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    returns: list[float] = []
    trade_returns: list[float] = []
    wins = 0
    gross_profit = 0.0
    gross_loss = 0.0
    entries = exits = 0
    side_cost = side_cost_bps / 10000.0
    turnover_costs = 0.0

    for k in range(start, end - 1):
        signal_index = k - 1
        exited_now = False
        if position:
            reason = exit_reason(rows, signal_index, strategy, position, stop, held)
            if reason:
                exit_price = float(rows[k]["open"])
                raw_trade = position * (exit_price / entry_price - 1.0)
                net_trade = raw_trade - 2.0 * side_cost
                trade_returns.append(net_trade)
                if net_trade > 0:
                    wins += 1
                    gross_profit += net_trade
                elif net_trade < 0:
                    gross_loss += -net_trade
                exits += 1
                turnover_costs += side_cost
                position = 0
                exited_now = True
        if not position and not exited_now:
            sig = signal_at(rows, signal_index, strategy, daily=rows[0].get("timeframe") == "daily")
            if sig == wanted:
                position = wanted
                entry_price = float(rows[k]["open"])
                entry_index = k
                stop = float(rows[signal_index]["low"] if wanted == 1 else rows[signal_index]["high"])
                held = 0
                entries += 1
                turnover_costs += side_cost
        bar_return = 0.0
        if position:
            p0, p1 = float(rows[k]["open"]), float(rows[k + 1]["open"])
            if p0 <= 0 or p1 <= 0:
                return None
            bar_return = position * (p1 / p0 - 1.0)
            held += 1
        cost_now = 0.0
        # Entry/exit costs are charged at the execution open.
        if (position and entry_index == k) or exited_now:
            cost_now = side_cost
        net = bar_return - cost_now
        returns.append(net)
        equity *= max(1.0 + net, 1e-12)
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1.0)

    # Liquidate at the last available open; do not assume a fill at the final close.
    if position:
        exit_price = float(rows[end - 1]["open"])
        raw_trade = position * (exit_price / entry_price - 1.0)
        net_trade = raw_trade - 2.0 * side_cost
        trade_returns.append(net_trade)
        if net_trade > 0:
            wins += 1
            gross_profit += net_trade
        elif net_trade < 0:
            gross_loss += -net_trade
        exits += 1
        turnover_costs += side_cost
        # Charge final liquidation to equity as a separate cost.
        equity *= max(1.0 - side_cost, 1e-12)
        max_dd = min(max_dd, equity / max(peak, 1e-12) - 1.0)

    if not returns:
        return None
    first = date.fromisoformat(str(rows[start]["date"])[:10])
    last = date.fromisoformat(str(rows[end - 1]["date"])[:10])
    years = max((last - first).days / 365.25, 1 / 365.25)
    total = (equity - 1.0) * 100.0
    cagr = (equity ** (1.0 / years) - 1.0) * 100.0 if equity > 0 else None
    ntrades = len(trade_returns)
    return {
        "trades": ntrades, "entries": entries, "exits": exits,
        "win_rate_pct": wins / ntrades * 100.0 if ntrades else None,
        "profit_factor": gross_profit / gross_loss if gross_loss > 0 else (None if gross_profit == 0 else 999.0),
        "total_return_pct": total, "cagr_pct": cagr,
        "max_drawdown_pct": max_dd * 100.0,
        "cost_bps_per_side": side_cost_bps, "estimated_round_trip_cost_bps": side_cost_bps * 2,
        "equity_observations": len(returns), "turnover_cost_fraction": turnover_costs,
        "period_start": first.isoformat(), "period_end": last.isoformat(),
    }


def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str, float], list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault((row["timeframe"], row["strategy"], row["direction"], row["cost_bps_per_side"]), []).append(row)
    result = []
    for (tf, strategy, direction, cost), items in sorted(groups.items()):
        cagr = [x["cagr_pct"] for x in items if x["cagr_pct"] is not None]
        rets = [x["total_return_pct"] for x in items]
        result.append({
            "timeframe": tf, "strategy": strategy, "direction": direction,
            "cost_bps_per_side": cost, "instrument_count": len(items),
            "positive_instruments": sum(x > 0 for x in rets),
            "median_total_return_pct": statistics.median(rets),
            "median_cagr_pct": statistics.median(cagr) if cagr else None,
            "median_max_drawdown_pct": statistics.median(x["max_drawdown_pct"] for x in items),
            "total_trades": sum(x["trades"] for x in items),
            "median_trades_per_instrument": statistics.median(x["trades"] for x in items),
            "median_win_rate_pct": statistics.median(x["win_rate_pct"] for x in items if x["win_rate_pct"] is not None) if any(x["win_rate_pct"] is not None for x in items) else None,
            "median_profit_factor": statistics.median(x["profit_factor"] for x in items if x["profit_factor"] is not None) if any(x["profit_factor"] is not None for x in items) else None,
        })
    return result


def load_data(data_dir: Path, calendar_path: Path) -> tuple[dict[tuple[str, str], list[dict[str, Any]]], dict[str, Any]]:
    mapping = load_calendar(calendar_path)
    data: dict[tuple[str, str], list[dict[str, Any]]] = {}
    audit: dict[str, Any] = {}
    for path in sorted(data_dir.glob("*_daily.csv")):
        symbol = path.name.removesuffix("_daily.csv")
        for tf in ("daily", "hourly"):
            source = data_dir / f"{symbol}_{tf}.csv"
            try:
                raw, stats = read_rows(source, mapping)
            except ValueError as exc:
                audit[f"{symbol}_{tf}"] = {"status": "rejected", "reason": str(exc)}
                continue
            if stats["invalid"] > 0 or stats["duplicates"] > 0:
                audit[f"{symbol}_{tf}"] = {"status": "rejected", **stats}
                continue
            if tf == "daily":
                raw = merge_daily_sessions(raw)
            if len(raw) >= MIN_BARS:
                for row in raw:
                    row["timeframe"] = tf
                data[(symbol, tf)] = raw
                audit[f"{symbol}_{tf}"] = {"status": "ok", **stats, "bars": len(raw)}
            else:
                audit[f"{symbol}_{tf}"] = {"status": "insufficient_bars", **stats, "bars": len(raw)}
    return data, audit


def periods_for(rows: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    dates = [date.fromisoformat(str(x["date"])[:10]) for x in rows]
    periods: dict[str, tuple[int, int]] = {}
    # Use fixed chronological calendar boundaries. Signals warm up on prior bars,
    # but every evaluation segment begins flat. The latest period is untouched.
    for name, first, last in (
        ("train", date(2022, 10, 24), date(2024, 12, 31)),
        ("validation", date(2025, 1, 1), date(2025, 12, 31)),
        ("untouched_test", date(2026, 1, 1), dates[-1]),
    ):
        start = next((i for i, d in enumerate(dates) if d >= first), None)
        end = next((i for i, d in enumerate(dates) if d > last), len(rows))
        if start is not None and end - start >= MIN_BARS:
            periods[name] = (start, end)
    return periods


def run(data_dir: Path, calendar_path: Path, output_dir: Path) -> dict[str, Any]:
    data, audit = load_data(data_dir, calendar_path)
    catalog = json.loads(Path("config/price_action_strategy_pool.json").read_text(encoding="utf-8"))
    definitions = catalog["strategies"]
    raw_results: list[dict[str, Any]] = []
    excluded: Counter[str] = Counter()
    for (symbol, tf), rows in sorted(data.items()):
        eligible = [s for s in definitions if tf in s["timeframe"].split(" and ") or (tf == "daily" and s["timeframe"] == "daily only")]
        periods = periods_for(rows)
        for period, (start, end) in periods.items():
            for strategy in eligible:
                for direction in ("LONG", "SHORT"):
                    for cost in COSTS_BPS_PER_SIDE:
                        metric = backtest(rows, strategy["id"], direction, start, end, cost)
                        if metric is None:
                            excluded["period_too_short_or_invalid"] += 1
                            continue
                        raw_results.append({"symbol": symbol, "timeframe": tf, "period": period,
                                            "strategy": strategy["id"], "direction": direction, **metric})
    summary = summarize(raw_results)
    if not raw_results:
        raise SystemExit("No eligible strategy results; inspect stored candles and calendar mapping.")
    calendar_doc = json.loads(calendar_path.read_text(encoding="utf-8"))
    report = {
        "run_date": date.today().isoformat(), "read_only": True, "live_trading": False, "broker_access": False,
        "indicator_usage": False, "inputs": ["open", "high", "low", "close"],
        "source": "persisted MOEX ISS candle snapshot; no candle download performed",
        "data_audit": audit, "calendar_coverage_complete": bool(calendar_doc.get("coverage_complete", False)),
        "calendar_unmapped_dates": calendar_doc.get("unmapped_calendar_dates", 0),
        "period_policy": "train 2022-10-24..2024-12-31; validation 2025; untouched test 2026-to-latest; flat at each period start; pre-period bars used only for signal warm-up",
        "cost_policy": "5, 10, 20 bps per side charged on each entry and exit; no borrow, financing, taxes or impact model",
        "execution_policy": "completed-bar signals; next-bar-open entry/exit; stop checks use prior completed close; no intrabar look-ahead; one position per instrument/strategy",
        "strategy_definitions": {s["id"]: {"family": s["family"], "long": s["long"], "short": s["short"],
                                                 "invalidation": s["invalidation"], "exit": s["exit"]} for s in definitions},
        "summary": summary, "instrument_results": raw_results, "exclusions": dict(excluded),
        "limitations": [
            "The archive is a bounded current eligible stock sample, not the complete MOEX universe; survivorship bias is possible.",
            "Only actual daily/hourly candles in the persisted snapshot are tested; no futures are assumed.",
            "Calendar coverage is incomplete; unmapped weekdays retain source dates and unmapped weekends are excluded by the shared loader.",
            "Short borrow, financing, taxes, corporate actions/dividends, market impact and instrument-specific fees are not modeled.",
            "The 2026 untouched test is partial; its annualized result is provisional, not a completed-year result.",
            "Fixed simple structural exits are research definitions and may not represent executable stop orders; stop checks occur on completed closes.",
            "This is per-instrument testing, not a capital-weighted deployable portfolio simulation."
        ]
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "price_action_research.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for filename, rows in (("price_action_research_instruments.csv", raw_results),
                           ("price_action_research_summary.csv", summary)):
        with (output_dir / filename).open("w", newline="", encoding="utf-8") as handle:
            if rows:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    print(json.dumps({"instruments": len(data), "audit_files": len(audit), "result_rows": len(raw_results),
                      "summary_rows": len(summary), "excluded": dict(excluded)}, ensure_ascii=False))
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
