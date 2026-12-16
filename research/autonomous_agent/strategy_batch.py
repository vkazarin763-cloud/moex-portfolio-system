"""Deterministic, pre-registered strategy batch for roll-aware MOEX Si research.

This is a research-only vertical slice. It reuses the audited causal series and
execution-cost model; it does not connect to brokers or submit orders.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from datetime import date
from pathlib import Path

from research.carver_moex.roll_audit import audit_roll_calendar
from research.autonomous_agent.regime_selector import REGIME_RULES, classify_market_regimes\nfrom research.carver_moex.strategy_backtest_quarterly import (
    FINAM_FUTURES_SELL_RATE,
    _execution_cost,
    _simulate,
    build_causal_series,
)

# Frozen before execution. No parameter search or automatic threshold tuning.
HYPOTHESES = {
    "trend_20": {"family": "time_series_momentum", "rule": "close[t] vs close[t-20]"},
    "trend_60": {"family": "time_series_momentum", "rule": "close[t] vs close[t-60]"},
    "breakout_20": {"family": "channel_breakout", "rule": "close[t] above/below prior 20 closes"},
    "mean_reversion_20": {"family": "mean_reversion", "rule": "fade 20-close z-score beyond +/-1.5"},
}
TICK_SCENARIOS = (0.5, 1.0, 2.0)
OOS_FRACTION = 0.40
SELL_RATE = FINAM_FUTURES_SELL_RATE


def build_hypothesis_signals(rows: list[dict]) -> dict[str, list[int]]:
    closes = [float(row["adjusted_close"]) for row in rows]
    result = {name: [0] * len(rows) for name in HYPOTHESES}
    for i, close in enumerate(closes):
        if i >= 20:
            prior = closes[i-20:i]
            result["trend_20"][i] = (close > closes[i-20]) - (close < closes[i-20])
            result["breakout_20"][i] = (close > max(prior)) - (close < min(prior))
            mean = statistics.mean(prior)
            sd = statistics.stdev(prior) if len(prior) > 1 else 0.0
            z = (close - mean) / sd if sd else 0.0
            result["mean_reversion_20"][i] = -1 if z >= 1.5 else (1 if z <= -1.5 else 0)
        if i >= 60:
            result["trend_60"][i] = (close > closes[i-60]) - (close < closes[i-60])
    return result


def _trade_log(series: dict, signal: list[int], start: int, ticks: float) -> list[dict]:
    rows, dates, indexes = series["rows"], series["dates"], series["indexes"]
    trades = []
    active = None
    for i in range(max(start, 0), len(rows)-1):
        side = signal[i]
        day, next_day = dates[i], dates[i+1]
        contract = rows[i]["active_after_close"]
        price = float(indexes[contract][day]["close"])
        next_price = float(indexes[contract][next_day]["close"])
        pnl = side * (next_price-price) if side else 0.0
        if active and side != active["side"]:
            active["exit_date"] = day.isoformat()
            active["holding_sessions"] = i-active["start_index"]
            trades.append(active)
            active = None
        if side and active is None:
            active = {"side": side, "entry_date": day.isoformat(),
                      "start_index": i, "gross_pnl_rub_per_contract": 0.0}
        if side and active:
            active["gross_pnl_rub_per_contract"] += pnl
    if active:
        active["exit_date"] = dates[-1].isoformat()
        active["holding_sessions"] = len(rows)-1-active["start_index"]
        trades.append(active)
    for trade in trades:
        trade.pop("start_index", None)
        trade["direction"] = "LONG" if trade.pop("side") > 0 else "SHORT"
        trade["gross_pnl_rub_per_contract"] = round(trade["gross_pnl_rub_per_contract"], 2)
        trade["costs_included_in_trade_pnl"] = False
        trade["cost_scenario_ticks_per_side"] = ticks
    return trades


def run_batch(payload: dict, tick_scenarios=TICK_SCENARIOS) -> dict:
    audit = audit_roll_calendar(payload, expiry_buffer_days=7)
    series = build_causal_series(payload, audit)
    signals = build_hypothesis_signals(series["rows"])
    oos_start = max(61, int(len(series["rows"]) * (1-OOS_FRACTION)))
    sim_start = max(0, oos_start-1)
    results = []
    trade_logs = {}
    for name, signal in signals.items():
        for ticks in tick_scenarios:
            metrics = _simulate(series, signal, float(ticks), sim_start, SELL_RATE)
            results.append({
                "hypothesis_id": name,
                "family": HYPOTHESES[name]["family"],
                "rule": HYPOTHESES[name]["rule"],
                "sample": "last_40pct_out_of_sample",
                "ticks_per_side": float(ticks),
                **metrics,
            })
            trade_logs[f"{name}|{ticks}"] = _trade_log(series, signal, sim_start, float(ticks))
    ranked = sorted(
        [x for x in results if x["ticks_per_side"] == max(tick_scenarios)],
        key=lambda x: x["net_pnl_rub_per_contract"], reverse=True,
    )
    for row in ranked:
        row["decision"] = (
            "advance_to_robustness" if row["net_pnl_rub_per_contract"] > 0
            and row["trading_days"] >= 100 else "reject_or_inconclusive"
        )
    return {
        "schema_version": 1,
        "agent": "autonomous_moex_strategy_batch",
        "status": "research_only",
        "instrument": "Si quarterly futures",
        "period": {"from": series["first_date"], "to": series["last_date"]},
        "bars": len(series["rows"]),
        "hypotheses": HYPOTHESES,
        "pre_registration": {
            "oos_fraction": OOS_FRACTION,
            "oos_start": series["dates"][oos_start].isoformat(),
            "roll_expiry_buffer_days": 7,
            "tick_cost_scenarios_per_side": list(tick_scenarios),
            "finam_sell_commission_rate": SELL_RATE,
            "buy_commission_rate": 0.0,
            "parameters_optimized": False,
        },
        "results": results,
        "ranking_at_highest_cost": ranked,
        "trade_log": trade_logs,
        "interpretation_limits": [
            "One contract family only; this is a first vertical slice, not a diversified portfolio.",
            "Daily OHLCV cannot identify realized spread or market impact; tick scenarios are proxies.",
            "Per-contract point P/L is not account return and excludes margin, taxes and capital sizing.",
            "A positive result is only eligible for further robustness work, never live deployment.",
            "No funding/carry component is modeled for quarterly Si futures.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="MOEX ISS raw quarterly-contract JSON")
    parser.add_argument("--output", default="autonomous-strategy-batch.json")
    args = parser.parse_args()
    report = run_batch(json.loads(Path(args.input).read_text(encoding="utf-8")))
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({
        "period": report["period"], "oos_start": report["pre_registration"]["oos_start"],
        "ranked": report["ranking_at_highest_cost"], "trade_log_groups": len(report["trade_log"]),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
