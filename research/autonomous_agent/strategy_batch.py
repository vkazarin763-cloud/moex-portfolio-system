"""Deterministic, pre-registered strategy batch for roll-aware MOEX Si research."""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

from research.carver_moex.roll_audit import audit_roll_calendar
from research.autonomous_agent.regime_selector import REGIME_RULES, classify_market_regimes
from research.carver_moex.strategy_backtest_quarterly import (
    FINAM_FUTURES_SELL_RATE, SI_TICK_VALUE_RUB, _execution_cost,
    _sell_fee, _simulate, build_causal_series,
)

HYPOTHESES = {
    "trend_20": {"family": "time_series_momentum", "rule": "close[t] vs close[t-20]"},
    "trend_60": {"family": "time_series_momentum", "rule": "close[t] vs close[t-60]"},
    "breakout_20": {"family": "channel_breakout", "rule": "close[t] above/below prior 20 closes"},
    "mean_reversion_20": {"family": "mean_reversion", "rule": "fade 20-close z-score beyond +/-1.5"},
}
TICK_SCENARIOS = (0.5, 1.0, 2.0)
OOS_FRACTION = 0.40
SELL_RATE = FINAM_FUTURES_SELL_RATE
MIN_REGIME_SESSIONS = 60
MIN_ACTIVE_SESSIONS = 20


def build_hypothesis_signals(rows: list[dict]) -> dict[str, list[int]]:
    closes = [float(row["adjusted_close"]) for row in rows]
    result = {name: [0] * len(rows) for name in HYPOTHESES}
    for i, close in enumerate(closes):
        if i >= 20:
            prior = closes[i-20:i]
            result["trend_20"][i] = (close > closes[i-20]) - (close < closes[i-20])
            result["breakout_20"][i] = (close > max(prior)) - (close < min(prior))
            mean, sd = statistics.mean(prior), statistics.stdev(prior)
            z = (close - mean) / sd if sd else 0.0
            result["mean_reversion_20"][i] = -1 if z >= 1.5 else (1 if z <= -1.5 else 0)
        if i >= 60:
            result["trend_60"][i] = (close > closes[i-60]) - (close < closes[i-60])
    return result


def _regime_strategy_matrix(series, signal, regimes, ticks, start, sell_rate):
    rows, dates, indexes = series["rows"], series["dates"], series["indexes"]
    buckets = {}
    old_position = signal[start-1] if start > 0 else 0
    for i in range(start, len(rows)-1):
        regime = regimes[i]["composite_regime"]
        row, day, next_day = rows[i], dates[i], dates[i+1]
        new_position = signal[i]
        commission, tick_cost, _ = _execution_cost(old_position, new_position, row, indexes, day, ticks, sell_rate)
        contract = row["active_after_close"]
        price = float(indexes[contract][day]["close"])
        next_price = float(indexes[contract][next_day]["close"])
        gross = new_position * (next_price-price)
        net = gross - commission - tick_cost
        if regime != "insufficient_history":
            b = buckets.setdefault(regime, {"sessions": 0, "active_sessions": 0, "gross_pnl_rub_per_contract": 0.0,
                "commission_rub_per_contract": 0.0, "tick_cost_rub_per_contract": 0.0, "net_pnl_rub_per_contract": 0.0,
                "positive_net_sessions": 0})
            b["sessions"] += 1
            b["active_sessions"] += int(new_position != 0)
            b["gross_pnl_rub_per_contract"] += gross
            b["commission_rub_per_contract"] += commission
            b["tick_cost_rub_per_contract"] += tick_cost
            b["net_pnl_rub_per_contract"] += net
            b["positive_net_sessions"] += int(net > 0)
        old_position = new_position

    # Match _simulate: final liquidation costs belong to the final held interval.
    if len(rows) > start+1:
        regime = regimes[-2]["composite_regime"]
        if regime != "insufficient_history" and regime in buckets:
            position = old_position
            final_row, final_day = rows[-1], dates[-1]
            contract = final_row["active_after_close"]
            close = float(indexes[contract][final_day]["close"])
            fee = _sell_fee(close, max(position, 0), sell_rate)
            tick = abs(position) * ticks * SI_TICK_VALUE_RUB
            b = buckets[regime]
            b["commission_rub_per_contract"] += fee
            b["tick_cost_rub_per_contract"] += tick
            b["net_pnl_rub_per_contract"] -= fee + tick

    matrix = {}
    for regime, values in sorted(buckets.items()):
        matrix[regime] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in values.items()}
    return matrix


def select_research_candidates(matrix_by_strategy):
    """Conservative descriptive selector; never routes orders or claims statistical proof."""
    regimes = sorted({regime for matrix in matrix_by_strategy.values() for regime in matrix})
    decisions = {}
    for regime in regimes:
        eligible = []
        for strategy, matrix in matrix_by_strategy.items():
            item = matrix.get(regime)
            if not item:
                continue
            if (item["sessions"] >= MIN_REGIME_SESSIONS
                and item["active_sessions"] >= MIN_ACTIVE_SESSIONS
                and item["net_pnl_rub_per_contract"] > 0):
                eligible.append((item["net_pnl_rub_per_contract"] / item["sessions"], strategy, item))
        if eligible:
            eligible.sort(reverse=True)
            expectancy, winner, stats = eligible[0]
            decisions[regime] = {"decision": "research_candidate", "strategy": winner,
                "net_pnl_per_regime_session_rub": round(expectancy, 2),
                "sessions": stats["sessions"], "active_sessions": stats["active_sessions"],
                "note": "Positive net historical result after modeled costs; requires walk-forward confirmation. Not a trade signal."}
        else:
            decisions[regime] = {"decision": "no_selection", "strategy": None,
                "note": "Insufficient sample or no positive net result after modeled costs."}
    return decisions


def _trade_log(series, signal, start, ticks):
    rows, dates, indexes = series["rows"], series["dates"], series["indexes"]
    trades, active = [], None
    for i in range(max(start, 0), len(rows)-1):
        side, day, next_day = signal[i], dates[i], dates[i+1]
        contract = rows[i]["active_after_close"]
        price, next_price = float(indexes[contract][day]["close"]), float(indexes[contract][next_day]["close"])
        pnl = side * (next_price-price) if side else 0.0
        if active and side != active["side"]:
            active["exit_date"], active["holding_sessions"] = day.isoformat(), i-active["start_index"]
            trades.append(active)
            active = None
        if side and active is None:
            active = {"side": side, "entry_date": day.isoformat(), "start_index": i, "gross_pnl_rub_per_contract": 0.0}
        if side and active:
            active["gross_pnl_rub_per_contract"] += pnl
    if active:
        active["exit_date"], active["holding_sessions"] = dates[-1].isoformat(), len(rows)-1-active["start_index"]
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
    regimes = classify_market_regimes(series["rows"])
    oos_start = max(61, int(len(series["rows"]) * (1-OOS_FRACTION)))
    sim_start = max(0, oos_start-1)
    results, trade_logs = [], {}
    matrices = {}
    highest_cost = max(tick_scenarios)
    for name, signal in signals.items():
        for ticks in tick_scenarios:
            metrics = _simulate(series, signal, float(ticks), sim_start, SELL_RATE)
            results.append({"hypothesis_id": name, "family": HYPOTHESES[name]["family"],
                "rule": HYPOTHESES[name]["rule"], "sample": "last_40pct_out_of_sample",
                "ticks_per_side": float(ticks), **metrics})
            trade_logs[f"{name}|{ticks}"] = _trade_log(series, signal, sim_start, float(ticks))
            if float(ticks) == float(highest_cost):
                matrices[name] = _regime_strategy_matrix(series, signal, regimes, float(ticks), sim_start, SELL_RATE)
    ranked = sorted([x for x in results if x["ticks_per_side"] == highest_cost],
                    key=lambda x: x["net_pnl_rub_per_contract"], reverse=True)
    for row in ranked:
        row["decision"] = ("advance_to_robustness" if row["net_pnl_rub_per_contract"] > 0 and row["trading_days"] >= 100
                           else "reject_or_inconclusive")
    return {
        "schema_version": 2, "agent": "autonomous_moex_strategy_batch", "status": "research_only",
        "instrument": "Si quarterly futures",
        "period": {"from": series["first_date"], "to": series["last_date"]}, "bars": len(series["rows"]),
        "hypotheses": HYPOTHESES,
        "pre_registration": {"oos_fraction": OOS_FRACTION, "oos_start": series["dates"][oos_start].isoformat(),
            "roll_expiry_buffer_days": 7, "tick_cost_scenarios_per_side": list(tick_scenarios),
            "finam_sell_commission_rate": SELL_RATE, "buy_commission_rate": 0.0, "parameters_optimized": False},
        "market_regime_rules": REGIME_RULES,
        "regime_strategy_matrix_at_highest_cost": matrices,
        "regime_research_selection": select_research_candidates(matrices),
        "regime_timeline": regimes,
        "results": results, "ranking_at_highest_cost": ranked, "trade_log": trade_logs,
        "interpretation_limits": [
            "One contract family only; not a diversified portfolio.",
            "Daily OHLCV cannot identify realized spread or market impact; tick scenarios are proxies.",
            "Per-contract point P/L is not account return; margin, taxes and capital sizing are excluded.",
            "A positive result is only eligible for walk-forward robustness work, never live deployment.",
            "No funding/carry component is modeled for quarterly Si futures.",
            "Regime selection is descriptive and research-only; it is not statistically validated and cannot send orders.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="MOEX ISS raw quarterly-contract JSON")
    parser.add_argument("--output", default="autonomous-strategy-batch.json")
    args = parser.parse_args()
    report = run_batch(json.loads(Path(args.input).read_text(encoding="utf-8")))
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({"period": report["period"], "oos_start": report["pre_registration"]["oos_start"],
        "ranked": report["ranking_at_highest_cost"], "regime_selection": report["regime_research_selection"],
        "trade_log_groups": len(report["trade_log"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
