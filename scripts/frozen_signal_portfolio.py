#!/usr/bin/env python3
"""Frozen-signal portfolio feasibility test; research only, no execution."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.price_prediction_engine import load_data
    from scripts.close_location_persistence_e08 import detect_events as detect_e08, fit_buckets as fit_e08_buckets, bucket_for
except ModuleNotFoundError:
    from price_prediction_engine import load_data
    from close_location_persistence_e08 import detect_events as detect_e08, fit_buckets as fit_e08_buckets, bucket_for

MAX_POSITIONS = 5
SLOT_WEIGHT = 1.0 / MAX_POSITIONS
PERIODS = {
    "train": ("0000-01-01", "2024-12-31"),
    "validation_2025": ("2025-01-01", "2025-12-31"),
    "test_2026_partial": ("2026-01-01", None),
}
COSTS = (10, 20, 30, 50)
E08_H = 5
FALSE_BREAKDOWN_H = 3

def detect_frozen_signals(histories):
    """Frozen E08 flat-continuation H5 and false-breakdown SHORT H3 only."""
    e08_events = detect_e08(histories)
    thresholds = fit_e08_buckets(e08_events)
    signals = []
    for event in e08_events:
        if bucket_for(event["cumulative_return"], thresholds) != "flat":
            continue
        rows = histories[event["symbol"]]
        i = event["index"]
        if i + E08_H >= len(rows):
            continue
        signals.append({
            "strategy": "e08_flat_continuation_h5", "symbol": event["symbol"],
            "signal_date": event["signal_date"], "entry_date": rows[i+1]["date"],
            "exit_date": rows[i+E08_H]["date"], "direction": int(event["clv_sign"]),
            "direction_name": "LONG" if event["clv_sign"] > 0 else "SHORT",
            "entry_open": float(rows[i+1]["open"]), "horizon": E08_H,
        })
    for symbol, rows in histories.items():
        for i in range(20, len(rows) - FALSE_BREAKDOWN_H):
            prior_low = min(float(x["low"]) for x in rows[i-20:i])
            low, close = float(rows[i]["low"]), float(rows[i]["close"])
            if low < prior_low and close > prior_low:
                signals.append({
                    "strategy": "false_breakdown_short_h3", "symbol": symbol,
                    "signal_date": rows[i]["date"], "entry_date": rows[i+1]["date"],
                    "exit_date": rows[i+FALSE_BREAKDOWN_H]["date"], "direction": -1,
                    "direction_name": "SHORT", "entry_open": float(rows[i+1]["open"]),
                    "horizon": FALSE_BREAKDOWN_H,
                })
    # Purge trades that cross split boundaries. Signals are otherwise frozen.
    signals.sort(key=lambda x: (x["entry_date"], x["symbol"], x["strategy"]))
    return signals, thresholds

def max_drawdown(values):
    peak = values[0] if values else 1.0
    worst = 0.0
    for value in values:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1.0)
    return worst

def simulate_period(histories, signals, start, end, cost_bps):
    """Daily marked NAV; five fixed 20%-of-NAV slots, cash otherwise idle."""
    dates = sorted({r["date"] for rows in histories.values() for r in rows
                    if r["date"] >= start and (end is None or r["date"] <= end)})
    if len(dates) < 2:
        return {"observations": len(dates), "error": "insufficient dates"}
    by_symbol_date = {s: {r["date"]: r for r in rows} for s, rows in histories.items()}
    entries = defaultdict(list)
    for sig in signals:
        if sig["signal_date"] < start or (end is not None and sig["exit_date"] > end):
            continue
        if sig["entry_date"] not in dates or sig["exit_date"] not in dates:
            continue
        entries[sig["entry_date"]].append(sig)
    cash = 1.0
    minimum_cash = cash
    positions = {}
    nav_curve = [1.0]
    daily_rows = []
    skipped_capacity = 0
    skipped_symbol_busy = 0
    entered_count = 0
    exited_count = 0
    peak_positions = 0
    cost_rate = cost_bps / 10000.0
    for day in dates:
        # Open new positions using the previous close NAV and fixed 20% slots.
        day_signals = sorted(entries.get(day, []), key=lambda x: (x["symbol"], x["strategy"]))
        for sig in day_signals:
            if len(positions) >= MAX_POSITIONS:
                skipped_capacity += 1
                continue
            if sig["symbol"] in positions:
                skipped_symbol_busy += 1
                continue
            bar = by_symbol_date[sig["symbol"]].get(day)
            if not bar:
                continue
            budget = min(SLOT_WEIGHT * nav_curve[-1] / (1.0 + cost_rate / 2.0),
                          cash / (1.0 + cost_rate / 2.0))
            if budget <= 0:
                continue
            entry = float(bar["open"])
            if not math.isfinite(entry) or entry <= 0:
                continue
            cash -= budget
            cash -= budget * cost_rate / 2.0
            minimum_cash = min(minimum_cash, cash)
            positions[sig["symbol"]] = {
                **sig, "entry_price": entry, "budget": budget,
                "last_mark": entry, "equity_value": budget,
            }
            entered_count += 1
            peak_positions = max(peak_positions, len(positions))
        # Mark to current close; absent symbol bars carry the last mark.
        exits = []
        for symbol, pos in list(positions.items()):
            bar = by_symbol_date[symbol].get(day)
            if bar:
                close = float(bar["close"])
                if close > 0 and math.isfinite(close):
                    pos["last_mark"] = close
                    pos["equity_value"] = pos["budget"] * (
                        1.0 + pos["direction"] * (close / pos["entry_price"] - 1.0)
                    )
            if pos["exit_date"] == day:
                exits.append(symbol)
        # Exit proceeds return to cash; short P&L is represented by collateral plus signed P&L.
        for symbol in exits:
            pos = positions.pop(symbol)
            cash += max(0.0, pos["equity_value"] - pos["budget"] * cost_rate / 2.0)
            minimum_cash = min(minimum_cash, cash)
            exited_count += 1
        nav = cash + sum(max(0.0, p["equity_value"]) for p in positions.values())
        if not math.isfinite(nav) or nav <= 0:
            raise RuntimeError("Portfolio NAV became non-positive or non-finite")
        daily_return = nav / nav_curve[-1] - 1.0
        nav_curve.append(nav)
        daily_rows.append({"date": day, "nav": nav, "daily_return": daily_return,
                           "open_positions": len(positions), "cash": cash})
    years = len(daily_rows) / 252.0
    total_return = nav_curve[-1] - 1.0
    cagr = nav_curve[-1] ** (1.0 / years) - 1.0 if years > 0 and nav_curve[-1] > 0 else -1.0
    daily = [x["daily_return"] for x in daily_rows]
    avg = statistics.fmean(daily) if daily else 0.0
    sd = statistics.pstdev(daily) if len(daily) > 1 else 0.0
    return {
        "observations": len(daily_rows), "start_date": dates[0], "end_date": dates[-1],
        "total_return_pct": total_return * 100, "annualized_return_pct": cagr * 100,
        "max_drawdown_pct": max_drawdown(nav_curve) * 100,
        "sharpe_daily_252": avg / sd * math.sqrt(252) if sd > 0 else None,
        "final_nav": nav_curve[-1], "ending_cash": cash, "minimum_cash": minimum_cash,
        "trades_entered": entered_count, "trades_exited": exited_count,
        "candidate_signals": sum(len(v) for v in entries.values()),
        "capacity_skips": skipped_capacity, "same_symbol_busy_skips": skipped_symbol_busy,
        "max_positions_cap": MAX_POSITIONS, "max_positions_observed": peak_positions,
        "slot_weight_pct": SLOT_WEIGHT * 100,
        "daily_equity_curve": daily_rows,
    }

def run(data_dir: Path, calendar_path: Path, out_dir: Path):
    histories, coverage = load_data(data_dir, calendar_path)
    calendar = json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"] = bool(calendar.get("coverage_complete", False))
    coverage["unmapped_calendar_dates"] = calendar.get("unmapped_calendar_dates", 0)
    signals, e08_thresholds = detect_frozen_signals(histories)
    reports = {}
    for period, (start, end) in PERIODS.items():
        reports[period] = {
            str(cost): simulate_period(histories, signals, start, end, cost)
            for cost in COSTS
        }
        for cost in COSTS:
            reports[period][str(cost)].pop("daily_equity_curve", None)
    # Isolated strategy ablations use the exact same portfolio rules.
    ablations = {}
    for strategy in ("e08_flat_continuation_h5", "false_breakdown_short_h3"):
        ablations[strategy] = {}
        subset = [s for s in signals if s["strategy"] == strategy]
        for period, (start, end) in PERIODS.items():
            ablations[strategy][period] = {
                str(cost): simulate_period(histories, subset, start, end, cost)
                for cost in COSTS
            }
            for cost in COSTS:
                ablations[strategy][period][str(cost)].pop("daily_equity_curve", None)
    report = {
        "run_date": date.today().isoformat(),
        "module": "Frozen Signal Portfolio Feasibility v1",
        "read_only": True, "live_trading": False, "broker_access": False,
        "data_source": "persisted daily OHLCV snapshot; no candle download",
        "universe": coverage,
        "frozen_strategies": {
            "e08_flat_continuation_h5": "three consecutive CLV >= +0.50 or <= -0.50; train q33/q67 price-path bucket must be flat; continuation direction; next-open entry; H5 close exit",
            "false_breakdown_short_h3": "current low below prior 20-session low and close back above prior low; frozen SHORT direction; next-open entry; H3 close exit",
        },
        "e08_train_thresholds": e08_thresholds,
        "portfolio_model": {
            "max_concurrent_positions": MAX_POSITIONS, "fixed_slot_weight": SLOT_WEIGHT,
            "capital_policy": "Each open position reserves at most 20% of current NAV at entry; remaining cash stays idle; no leverage; one position per symbol across strategies.",
            "signal_collision": "If multiple strategies signal the same symbol on the same entry date, alphabetical strategy order is used; an already-open symbol is skipped.",
            "entry": "next instrument-session open; position marked from entry open to close on entry day",
            "exit": "close after frozen H3 or H5 horizon",
            "costs": "round-trip 10/20/30/50 bps, split equally between entry and exit and charged on original notional",
            "shorts": "hypothetical; assumes collateral equal to allocated slot; borrow availability, borrow fee and financing are not modelled",
            "benchmark": "not included in v1; compare with cash and buy-and-hold in next audit if this engine passes basic validation",
        },
        "periods": reports,
        "single_strategy_ablations": ablations,
        "signal_counts": {name: sum(s["strategy"] == name for s in signals)
                          for name in ("e08_flat_continuation_h5", "false_breakdown_short_h3")},
        "limitations": [
            "The 2026 period is partial and is not an untouched future holdout; extensive prior discovery creates selection bias.",
            "E08 and false-breakdown candidates were selected after inspecting these same historical periods; results are exploratory.",
            "Flat costs do not model instrument-specific spread, market impact, taxes, corporate actions or short borrow/financing.",
            "Fixed 20% slots and five-position cap are a declared simulation convention, not a recommended allocation.",
            "No interest on idle cash; no dividends; no futures.",
            "The dataset's official session mapping is incomplete and survivorship bias may remain.",
            "Daily OHLC cannot validate exact auction/open execution or intraday stop-outs.",
            "This is a feasibility simulation, not a strategy approval or proof of 15% future returns.",
        ],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "frozen_signal_portfolio_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"instruments": coverage["instruments"], "signals": report["signal_counts"],
                      "portfolio_2025_30bps": reports["validation_2025"]["30"],
                      "portfolio_2026_30bps": reports["test_2026_partial"]["30"]},
                     ensure_ascii=False))
    return report

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", type=Path, default=Path("reports/multi_timeframe_candles"))
    p.add_argument("--calendar", type=Path, default=Path("reports/moex_stock_calendar.json"))
    p.add_argument("--out-dir", type=Path, default=Path("reports/research"))
    a = p.parse_args()
    run(a.data_dir, a.calendar, a.out_dir)

if __name__ == "__main__":
    main()
