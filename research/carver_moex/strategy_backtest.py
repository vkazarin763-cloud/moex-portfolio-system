"""Preliminary, transparent daily-bar proxies for MOEX Si research."""
from __future__ import annotations
import argparse, json, math, statistics
from pathlib import Path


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


def _metrics(name, bars, signal, cost_ticks_per_side, start, sample, commission_per_side):
    # Signal at close t, held only over close(t+1) -> close(t+2) interval.
    pos = [0] * len(bars)
    for i in range(1, len(bars)):
        pos[i] = signal[i-1]
    gross, costs, equity = [], [], [0.0]
    changes = 0
    for i in range(start, len(bars)):
        pnl = pos[i] * (float(bars[i]["adjusted_close"]) - float(bars[i-1]["adjusted_close"]))
        turnover = abs(pos[i] - pos[i-1])
        cost = turnover * (cost_ticks_per_side + commission_per_side)
        changes += turnover
        gross.append(pnl)
        costs.append(cost)
        equity.append(equity[-1] + pnl - cost)
    if start < len(pos):
        final_cost = abs(pos[-1]) * (cost_ticks_per_side + commission_per_side)
        if costs:
            costs[-1] += final_cost
            equity[-1] -= final_cost
        changes += abs(pos[-1])
    net = [g-c for g, c in zip(gross, costs)]
    peak = max_dd = 0.0
    for value in equity:
        peak = max(peak, value)
        max_dd = max(max_dd, peak-value)
    sd = _std(net)
    return {
        "sample": sample, "strategy": name, "cost_ticks_per_side": cost_ticks_per_side,
        "commission_rub_per_side": commission_per_side,
        "position_changes": sum(1 for i in range(start, len(pos)) if pos[i] != pos[i-1]),
        "turnover_units_including_final_exit": changes,
        "active_days": sum(bool(x) for x in pos[start:]),
        "gross_pnl_rub_per_contract": round(sum(gross), 2),
        "estimated_cost_rub_per_contract": round(sum(costs), 2),
        "net_pnl_rub_per_contract": round(sum(net), 2),
        "max_drawdown_rub_per_contract": round(max_dd, 2),
        "annualized_daily_sharpe": round(_mean(net)/sd*math.sqrt(252), 3) if sd else 0.0,
        "win_days_pct": round(100*sum(x > 0 for x in net)/len(net), 2) if net else 0.0,
        "note": "Brokerage commission is unverified. Tick-cost sensitivity is a proxy, not observed spread/slippage."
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
    oos_start = max(61, int(len(bars)*0.60))
    results = []
    for name, signal in signals.items():
        for cost in cost_scenarios:
            results.append(_metrics(name, bars, signal, float(cost), 1, "full", commission_per_side))
            results.append(_metrics(name, bars, signal, float(cost), oos_start, "out_of_sample_last_40pct", commission_per_side))
    return {
        "schema_version": 1, "status": "preliminary_research_only",
        "source_series": "MOEX ISS Si additive back-adjusted daily continuous series",
        "period": {"from": dates[0], "to": dates[-1]}, "bars": len(bars),
        "chronological_split": {"out_of_sample_start": dates[oos_start], "out_of_sample_end": dates[-1],
                                "parameters_fixed_without_optimization": True},
        "contract": {"symbol_family": "Si", "tick_value_rub": 1.0,
                     "source": "MOEX official FX futures parameters"},
        "execution_model": "Close signal; one-day lag; one contract; close-to-close point P/L; final liquidation cost.",
        "cost_model": {"scenarios_ticks_per_side": list(cost_scenarios),
                       "commission_rub_per_side": commission_per_side,
                       "commission_status": "unverified; zero default is not a claim of free brokerage",
                       "spread_slippage_status": "not observable in daily OHLCV; tick-cost scenarios are proxies"},
        "results": results,
        "limitations": [
            "Independent proxy rules, not copied or claimed to reproduce Robert Carver's book.",
            "Only about 2.5 years of daily data; statistical confidence is low.",
            "Adjusted prices generate signals; reported P/L is one-contract price-point P/L, not account return.",
            "No verified broker commission, bid/ask, market impact, intraday execution or historical fee schedule.",
            "No margin, financing, taxes, position sizing or portfolio diversification.",
            "Back-adjusted series is revised by future rolls and is not an executable price series.",
            "No profitability claim; all parameters are fixed and not optimized."
        ]
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", default="carver-si-2023-2026-continuous.json")
    p.add_argument("--output", default="carver-si-strategy-backtest.json")
    p.add_argument("--commission-per-side", type=float, default=0.0)
    a = p.parse_args()
    report = run_backtest(json.loads(Path(a.input).read_text(encoding="utf-8")),
                          commission_per_side=a.commission_per_side)
    Path(a.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"period": report["period"], "split": report["chronological_split"],
                      "results": report["results"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
