"""Preliminary daily-bar strategy proxies for MOEX Si, including Finam sell fees."""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path


FINAM_FUTURES_BUY_RATE = 0.0
FINAM_FUTURES_SELL_RATE = 0.0008
SI_CONTRACT_SIZE_USD = 1000.0


def _finam_sell_fee_rub(raw_price, sell_units, sell_rate):
    """Fee on a sell; Si raw quote is already RUB per 1,000 USD lot."""
    return sell_units * raw_price * sell_rate


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _std(xs):
    return statistics.stdev(xs) if len(xs) > 1 else 0.0


def _signals(bars):
    c = [float(x["adjusted_close"]) for x in bars]
    h = [float(x["adjusted_high"]) for x in bars]
    l = [float(x["adjusted_low"]) for x in bars]
    n = len(bars)
    out = {k: [0] * n for k in ("trend_20", "trend_60", "breakout_20", "mean_reversion_20")}
    for i in range(n):
        if i >= 20:
            out["trend_20"][i] = (c[i] > c[i-20]) - (c[i] < c[i-20])
            out["breakout_20"][i] = (c[i] > max(h[i-20:i])) - (c[i] < min(l[i-20:i]))
            w = c[i-19:i+1]
            sd = _std(w)
            z = (c[i] - _mean(w)) / sd if sd else 0.0
            out["mean_reversion_20"][i] = -1 if z >= 1.5 else (1 if z <= -1.5 else 0)
        if i >= 60:
            out["trend_60"][i] = (c[i] > c[i-60]) - (c[i] < c[i-60])
    return out


def _metrics(name, bars, signal, cost_ticks_per_side, start, sample,
             sell_rate, contract_size_usd):
    # Signal at close t, held from close t+1; one contract, close-to-close P/L.
    pos = [0] * len(bars)
    for i in range(1, len(bars)):
        pos[i] = signal[i-1]

    gross, tick_costs, finam_costs, net, equity = [], [], [], [], [0.0]
    changes = 0
    for i in range(start, len(bars)):
        previous, current = pos[i-1], pos[i]
        raw_price = float(bars[i].get("close", bars[i]["adjusted_close"]))
        pnl = current * (float(bars[i]["adjusted_close"]) -
                         float(bars[i-1]["adjusted_close"]))
        turnover = abs(current - previous)
        # A transition from long to short sells two contracts; short to long buys two.
        sell_units = max(previous - current, 0)
        tick_cost = turnover * cost_ticks_per_side
        finam_cost = _finam_sell_fee_rub(raw_price, sell_units, sell_rate)
        gross.append(pnl)
        tick_costs.append(tick_cost)
        finam_costs.append(finam_cost)
        net.append(pnl - tick_cost - finam_cost)
        equity.append(equity[-1] + net[-1])
        changes += turnover

    # Liquidate the final position. Closing a long is a sale; closing a short is a buy.
    if start < len(pos) and pos[-1] != 0 and net:
        raw_price = float(bars[-1].get("close", bars[-1]["adjusted_close"]))
        final_sell_units = max(pos[-1], 0)
        final_finam = _finam_sell_fee_rub(raw_price, final_sell_units, sell_rate)
        final_tick = abs(pos[-1]) * cost_ticks_per_side
        tick_costs[-1] += final_tick
        finam_costs[-1] += final_finam
        net[-1] -= final_tick + final_finam
        equity[-1] -= final_tick + final_finam
        changes += abs(pos[-1])

    peak = max_dd = 0.0
    for value in equity:
        peak = max(peak, value)
        max_dd = max(max_dd, peak-value)

    sd = _std(net)
    return {
        "sample": sample,
        "strategy": name,
        "cost_ticks_per_side": cost_ticks_per_side,
        "finam_futures_buy_rate": FINAM_FUTURES_BUY_RATE,
        "finam_futures_sell_rate": sell_rate,
        "si_contract_size_usd": contract_size_usd,
        "finam_sell_fee_basis_rub_per_contract": "raw Si close is already RUB per 1000 USD lot",
        "position_changes": sum(1 for i in range(start, len(pos)) if pos[i] != pos[i-1]),
        "turnover_units_including_final_exit": changes,
        "active_days": sum(bool(x) for x in pos[start:]),
        "gross_pnl_rub_per_contract": round(sum(gross), 2),
        "estimated_tick_cost_rub_per_contract": round(sum(tick_costs), 2),
        "estimated_finam_sell_commission_rub_per_contract": round(sum(finam_costs), 2),
        "estimated_cost_rub_per_contract": round(sum(tick_costs) + sum(finam_costs), 2),
        "net_pnl_rub_per_contract": round(sum(net), 2),
        "max_drawdown_rub_per_contract": round(max_dd, 2),
        "annualized_daily_sharpe": round(_mean(net)/sd*math.sqrt(252), 3) if sd else 0.0,
        "win_days_pct": round(100*sum(x > 0 for x in net)/len(net), 2) if net else 0.0,
        "note": "Finam fee is modeled only on sell transactions at 0.08% of raw Si close; MOEX quotes Si in RUB per 1000 USD lot, so do not multiply by 1000 again. Buy fee is 0%. Tick costs remain sensitivity proxies, not observed spread/slippage."
    }


def run_backtest(payload, cost_scenarios=(0.5, 1.0, 2.0),
                 finam_futures_sell_rate=FINAM_FUTURES_SELL_RATE,
                 contract_size_usd=SI_CONTRACT_SIZE_USD):
    bars = payload.get("bars", [])
    if len(bars) < 100:
        raise ValueError("at least 100 daily bars are required")
    dates = [x["date"] for x in bars]
    if dates != sorted(dates) or len(set(dates)) != len(dates):
        raise ValueError("bars must have unique ascending dates")
    if not 0 <= finam_futures_sell_rate < 1:
        raise ValueError("Finam sell commission rate must be between 0 and 1")
    if contract_size_usd <= 0:
        raise ValueError("contract size must be positive")
    if any(float(x["adjusted_close"]) <= 0 for x in bars):
        raise ValueError("adjusted closes must be positive")
    if any(float(x.get("close", x["adjusted_close"])) <= 0 for x in bars):
        raise ValueError("raw closes must be positive")

    signals = _signals(bars)
    oos_start = max(61, int(len(bars)*0.60))
    results = []
    for name, signal in signals.items():
        for cost in cost_scenarios:
            results.append(_metrics(name, bars, signal, float(cost), 1, "full",
                                    finam_futures_sell_rate, contract_size_usd))
            results.append(_metrics(name, bars, signal, float(cost), oos_start,
                                    "out_of_sample_last_40pct",
                                    finam_futures_sell_rate, contract_size_usd))
    return {
        "schema_version": 2,
        "status": "preliminary_research_only",
        "source_series": "MOEX ISS Si additive back-adjusted daily continuous series",
        "period": {"from": dates[0], "to": dates[-1]},
        "bars": len(bars),
        "chronological_split": {"out_of_sample_start": dates[oos_start],
                                "out_of_sample_end": dates[-1],
                                "parameters_fixed_without_optimization": True},
        "contract": {"symbol_family": "Si", "contract_size_usd": contract_size_usd,
                     "tick_value_rub": 1.0, "source": "MOEX official FX futures parameters"},
        "execution_model": "Close signal; one-day lag; one contract; close-to-close point P/L; final liquidation cost.",
        "cost_model": {
            "tick_cost_scenarios_per_side": list(cost_scenarios),
            "finam_futures_buy_rate": FINAM_FUTURES_BUY_RATE,
            "finam_futures_sell_rate": finam_futures_sell_rate,
            "finam_sell_fee_basis": "raw Si close in RUB per 1000 USD lot; MOEX quotes Si in RUB per lot",
            "finam_sell_fee_status": "user-supplied working assumption; 0% buy and 0.08% sell",
            "spread_slippage_status": "not observable in daily OHLCV; tick-cost scenarios are proxies"
        },
        "results": results,
        "limitations": [
            "Independent proxy rules, not copied or claimed to reproduce Robert Carver's book.",
            "Only about 2.5 years of daily data; statistical confidence is low.",
            "Adjusted prices generate signals; reported P/L is one-contract price-point P/L, not account return.",
            "Finam rates are user-supplied assumptions; actual tariff basis and any exchange fee require separate confirmation.",
            "No verified bid/ask, market impact, intraday execution or historical fee schedule.",
            "No margin, financing, taxes, position sizing or portfolio diversification.",
            "Back-adjusted series is revised by future rolls and is not an executable price series.",
            "No profitability claim; all parameters are fixed and not optimized."
        ]
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", default="carver-si-2023-2026-continuous.json")
    p.add_argument("--output", default="carver-si-strategy-backtest.json")
    p.add_argument("--finam-futures-sell-rate", type=float, default=FINAM_FUTURES_SELL_RATE)
    a = p.parse_args()
    report = run_backtest(
        json.loads(Path(a.input).read_text(encoding="utf-8")),
        finam_futures_sell_rate=a.finam_futures_sell_rate,
    )
    Path(a.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"period": report["period"], "split": report["chronological_split"],
                      "cost_model": report["cost_model"], "results": report["results"]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
