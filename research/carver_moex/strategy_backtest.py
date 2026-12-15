"""Transparent daily-bar prototype for three independent futures strategy proxies.

Signals use back-adjusted closes/highs/lows. P/L is one-contract price-point
P/L in RUB (MOEX Si tick value is RUB 1), with position changes charged by an
explicit per-side tick-cost sensitivity. Brokerage commission is deliberately
separate and defaults to unknown/not included. No live trading integration.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path


def _mean(values):
    return sum(values) / len(values) if values else 0.0


def _std(values):
    return statistics.stdev(values) if len(values) > 1 else 0.0


def _signals(bars):
    closes = [float(x["adjusted_close"]) for x in bars]
    highs = [float(x["adjusted_high"]) for x in bars]
    lows = [float(x["adjusted_low"]) for x in bars]
    n = len(bars)
    result = {"trend_20": [0] * n, "trend_60": [0] * n,
              "breakout_20": [0] * n, "mean_reversion_20": [0] * n}
    for i in range(n):
        if i >= 20 and closes[i - 20] > 0:
            result["trend_20"][i] = 1 if closes[i] > closes[i - 20] else (-1 if closes[i] < closes[i - 20] else 0)
            prior_high = max(highs[i - 20:i])
            prior_low = min(lows[i - 20:i])
            result["breakout_20"][i] = 1 if closes[i] > prior_high else (-1 if closes[i] < prior_low else 0)
            window = closes[i - 19:i + 1]
            avg, sd = _mean(window), _std(window)
            z = (closes[i] - avg) / sd if sd else 0.0
            result["mean_reversion_20"][i] = -1 if z >= 1.5 else (1 if z <= -1.5 else 0)
        if i >= 60:
            result["trend_60"][i] = 1 if closes[i] > closes[i - 60] else (-1 if closes[i] < closes[i - 60] else 0)
    return result


def _metrics(name, bars, signal, cost_ticks_per_side, tick_value=1.0, commission_per_side=0.0, evaluation_start=1, sample="full"):
    # A close-time signal is acted on no earlier than the next daily close.
    positions = [0] * len(bars)
    for i in range(1, len(bars)):
        positions[i] = signal[i - 1]
    daily_gross, daily_cost, equity = [], [], [0.0]
    changes = 0
    for i in range(1, len(bars)):
        pnl = positions[i] * (float(bars[i]["adjusted_close"]) - float(bars[i - 1]["adjusted_close"])) * tick_value
        turnover = abs(positions[i] - positions[i - 1])
        cost = turnover * (cost_ticks_per_side * tick_value + commission_per_side)
        changes += turnover
        daily_gross.append(pnl)
        daily_cost.append(cost)
        equity.append(equity[-1] + pnl - cost)
    # Liquidate the final position at the last close.
    if positions:
        final_cost = abs(positions[-1]) * (cost_ticks_per_side * tick_value + commission_per_side)
        daily_cost[-1] += final_cost
        equity[-1] -= final_cost
        changes += abs(positions[-1])
    net = [g - c for g, c in zip(daily_gross, daily_cost)]
    peak, max_dd = 0.0, 0.0
    for value in equity:
        peak = max(peak, value)
        max_dd = max(max_dd, peak - value)
    sd = _std(net)
    sharpe = (_mean(net) / sd * math.sqrt(252)) if sd else 0.0
    trades = sum(1 for i in range(1, len(positions)) if positions[i] != positions[i - 1])
    active = sum(1 for p in positions if p)
    return {
        "strategy": name,
        "cost_ticks_per_side": cost_ticks_per_side,
        "commission_rub_per_side": commission_per_side,
        "bars": len(bars),
        "trades_or_position_changes": trades,
        "contract_turnover_units_including_final_exit": changes,
        "active_days": active,
        "gross_pnl_rub_per_contract": round(sum(daily_gross), 2),
        "estimated_cost_rub_per_contract": round(sum(daily_cost), 2),
        "net_pnl_rub_per_contract": round(sum(net), 2),
        "max_drawdown_rub_per_contract": round(max_dd, 2),
        "annualized_daily_sharpe": round(sharpe, 3),
        "win_days_pct": round(100 * sum(1 for x in net if x > 0) / len(net), 2) if net else 0,
        "warning": "Daily close proxy; tick-cost sensitivity only. Brokerage commission, historical fee schedule, bid/ask and actual roll execution are not verified."
    }


def run_backtest(payload, cost_scenarios=(0.5, 1.0, 2.0), commission_per_side=0.0):
    bars = payload.get("bars", [])
    if len(bars) < 100:
        raise ValueError("at least 100 daily bars are required")
    dates = [x["date"] for x in bars]
    if dates != sorted(dates) or len(set(dates)) != len(dates):
        raise ValueError("bars must have unique ascending dates")
    if any(float(x["adjusted_close"]) <= 0 for x in bars):
        raise ValueError("adjusted closes must be positive")
    signals = _signals(bars)
    output = []
    for name, signal in signals.items():
        for cost in cost_scenarios:
            output.append(_metrics(name, bars, signal, float(cost), commission_per_side=commission_per_side))
    return {
        "schema_version": 1,
        "status": "preliminary_research_only",
        "source_series": "MOEX ISS Si additive back-adjusted daily continuous series",
        "period": {"from": dates[0], "to": dates[-1]},
        "bars": len(bars),
        "contract": {"symbol_family": "Si", "tick_value_rub": 1.0, "source": "MOEX official FX futures parameters"},
        "execution_model": "Signal at close; position becomes active from next daily close-to-close interval; one contract; final position liquidated at last close.",
        "cost_model": {
            "scenarios_ticks_per_side": list(cost_scenarios),
            "commission_rub_per_side": commission_per_side,
            "commission_status": "not verified; zero is a placeholder, not a claim that brokerage is free",
            "spread_slippage_status": "not observed in daily OHLCV; represented only by tick-cost sensitivity"
        },
        "results": output,
        "limitations": [
            "This is an initial proxy test, not a reproduction of Robert Carver's proprietary book rules.",
            "Only about 2.5 years of daily data are available; results are statistically weak.",
            "Signals use adjusted prices; P/L is price-point P/L per one contract and excludes verified broker fees.",
            "Daily OHLCV cannot establish intraday execution order, bid/ask spread, market impact or stop fills.",
            "No leverage, margin return, funding, taxes or portfolio sizing is modeled.",
            "Roll dates and back-adjustment are research assumptions; roll execution cost needs separate validation.",
            "No parameter optimization or profitability claim is made."
        ]
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="carver-si-2023-2026-continuous.json")
    parser.add_argument("--output", default="carver-si-strategy-backtest.json")
    parser.add_argument("--commission-per-side", type=float, default=0.0)
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = run_backtest(payload, commission_per_side=args.commission_per_side)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"period": report["period"], "bars": report["bars"], "results": report["results"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
