"""Preliminary one-contract strategy screening for MOEX perpetual futures.

Funding is deliberately excluded because historical SwapRate was not present
in the public daily-candle response. Results are screening estimates only.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import mean, stdev

from research.carver_moex.strategy_backtest import _signals

FINAM_FUTURES_SELL_RATE = 0.0008
COST_SCENARIOS = (0.5, 1.0, 2.0)


def contract_values(market_security: dict) -> dict:
    min_step = float(market_security["MINSTEP"])
    step_price = float(market_security["STEPPRICE"])
    lot_volume = float(market_security["LOTVOLUME"])
    if min_step <= 0 or step_price <= 0 or lot_volume <= 0:
        raise ValueError("MINSTEP, STEPPRICE and LOTVOLUME must be positive")
    return {
        "point_value_rub": step_price / min_step,
        "tick_value_rub": step_price,
        "lot_volume": lot_volume,
    }


def _sell_fee_rub(raw_price: float, sell_units: int, lot_volume: float,
                  sell_rate: float = FINAM_FUTURES_SELL_RATE) -> float:
    """User-supplied 0.08% sell fee on contract turnover in RUB."""
    return max(int(sell_units), 0) * raw_price * lot_volume * sell_rate


def _metrics(name: str, bars: list[dict], signal: list[int], *,
             point_value: float, tick_value: float, lot_volume: float,
             cost_ticks_per_side: float, start: int, sample: str) -> dict:
    pos = [0] * len(bars)
    for i in range(1, len(bars)):
        pos[i] = int(signal[i - 1])

    gross, tick_costs, finam_costs, net = [], [], [], []
    equity = [0.0]
    for i in range(start, len(bars)):
        previous, current = pos[i - 1], pos[i]
        raw_price = float(bars[i]["close"])
        pnl = current * (raw_price - float(bars[i - 1]["close"])) * point_value
        turnover = abs(current - previous)
        sell_units = max(previous - current, 0)
        tick_cost = turnover * cost_ticks_per_side * tick_value
        finam_cost = _sell_fee_rub(raw_price, sell_units, lot_volume)
        gross.append(pnl)
        tick_costs.append(tick_cost)
        finam_costs.append(finam_cost)
        net.append(pnl - tick_cost - finam_cost)
        equity.append(equity[-1] + net[-1])

    # Final liquidation: close long = sell; close short = buy.
    if start < len(pos) and pos[-1] != 0 and net:
        raw_price = float(bars[-1]["close"])
        final_sell_units = max(pos[-1], 0)
        final_fee = _sell_fee_rub(raw_price, final_sell_units, lot_volume)
        final_tick = abs(pos[-1]) * cost_ticks_per_side * tick_value
        tick_costs[-1] += final_tick
        finam_costs[-1] += final_fee
        net[-1] -= final_tick + final_fee
        equity[-1] -= final_tick + final_fee

    peak = max_dd = 0.0
    for value in equity:
        peak = max(peak, value)
        max_dd = max(max_dd, peak - value)
    daily_std = stdev(net) if len(net) > 1 else 0.0
    return {
        "sample": sample,
        "strategy": name,
        "cost_ticks_per_side": cost_ticks_per_side,
        "position_changes": sum(1 for i in range(start, len(pos)) if pos[i] != pos[i - 1]),
        "turnover_units_including_final_exit": sum(abs(pos[i] - pos[i - 1]) for i in range(start, len(pos))) + (abs(pos[-1]) if net and pos[-1] else 0),
        "active_days": sum(bool(x) for x in pos[start:]),
        "gross_pnl_rub_per_contract": round(sum(gross), 2),
        "estimated_tick_cost_rub_per_contract": round(sum(tick_costs), 2),
        "estimated_finam_sell_commission_rub_per_contract": round(sum(finam_costs), 2),
        "estimated_cost_rub_per_contract": round(sum(tick_costs) + sum(finam_costs), 2),
        "net_pnl_rub_per_contract": round(sum(net), 2),
        "max_drawdown_rub_per_contract": round(max_dd, 2),
        "annualized_daily_sharpe": round(mean(net) / daily_std * math.sqrt(252), 3) if daily_std else 0.0,
        "win_days_pct": round(100 * sum(x > 0 for x in net) / len(net), 2) if net else 0.0,
    }


def run_perpetual_backtest(payload: dict, cost_scenarios=COST_SCENARIOS) -> dict:
    instruments = payload.get("daily_bars", {})
    metadata = payload.get("metadata", {})
    results = []
    summaries = []
    for secid, bars in instruments.items():
        if len(bars) < 100:
            raise ValueError(f"{secid}: at least 100 daily bars are required")
        dates = [str(row["begin"])[:10] for row in bars]
        if dates != sorted(dates) or len(set(dates)) != len(dates):
            raise ValueError(f"{secid}: bars must have unique ascending dates")
        if any(float(row["close"]) <= 0 for row in bars):
            raise ValueError(f"{secid}: raw closes must be positive")
        rows = metadata.get(secid, {}).get("market_security", [])
        if not rows:
            raise ValueError(f"{secid}: missing exact MOEX contract metadata")
        spec = rows[0]
        if spec.get("SECID") != secid or spec.get("BOARDID") != "RFUD":
            raise ValueError(f"{secid}: exact SECID/primary board metadata mismatch")
        values = contract_values(spec)
        signals = _signals([
            {**row, "date": str(row["begin"])[:10],
             "adjusted_close": float(row["close"]),
             "adjusted_high": float(row["high"]),
             "adjusted_low": float(row["low"])}
            for row in bars
        ])
        oos_start = max(61, int(len(bars) * 0.60))
        summaries.append({
            "secid": secid,
            "period": {"from": dates[0], "to": dates[-1]},
            "bars": len(bars),
            **values,
            "min_step": float(spec["MINSTEP"]),
            "step_price": float(spec["STEPPRICE"]),
            "finam_sell_rate_assumption": FINAM_FUTURES_SELL_RATE,
            "out_of_sample_start": dates[oos_start],
        })
        for strategy, signal in signals.items():
            for cost in cost_scenarios:
                results.append({
                    "secid": secid,
                    **_metrics(strategy, bars, signal,
                               point_value=values["point_value_rub"],
                               tick_value=values["tick_value_rub"],
                               lot_volume=values["lot_volume"],
                               cost_ticks_per_side=float(cost),
                               start=1, sample="full"),
                })
                results.append({
                    "secid": secid,
                    **_metrics(strategy, bars, signal,
                               point_value=values["point_value_rub"],
                               tick_value=values["tick_value_rub"],
                               lot_volume=values["lot_volume"],
                               cost_ticks_per_side=float(cost),
                               start=oos_start, sample="out_of_sample_last_40pct"),
                })
    return {
        "schema_version": 1,
        "status": "preliminary_screening_excluding_funding",
        "source": "MOEX ISS daily candles and exact RFUD instrument metadata",
        "instruments": summaries,
        "execution_model": "Close signal; one-day lag; one contract; close-to-close P/L; final liquidation cost.",
        "cost_model": {
            "tick_cost_scenarios_per_side": list(cost_scenarios),
            "finam_futures_buy_rate": 0.0,
            "finam_futures_sell_rate": FINAM_FUTURES_SELL_RATE,
            "finam_fee_basis": "0.08% of raw price multiplied by MOEX LOTVOLUME; working assumption from user",
            "funding": "NOT INCLUDED: historical SwapRate was not present in the public daily-candle dataset",
        },
        "results": results,
        "limitations": [
            "This is an independent strategy proxy, not a reproduction of Robert Carver's proprietary book rules.",
            "Funding/SwapRate is excluded and can materially change perpetual-futures P/L.",
            "Historical SwapRate data may require an MOEX ISS historical-data subscription; no paid data was accessed.",
            "Finam fee rate is a user-supplied working assumption; actual tariff basis and exchange charges are not independently verified.",
            "Tick-cost scenarios are proxies, not observed historical bid/ask or slippage.",
            "No margin, financing beyond funding, taxes, position sizing or portfolio diversification.",
            "One-contract P/L is not account return. No profitability claim.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="carver-moex-perpetual-raw.json")
    parser.add_argument("--output", default="carver-moex-perpetual-strategy-backtest.json")
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = run_perpetual_backtest(payload)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"instruments": report["instruments"], "results": report["results"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
