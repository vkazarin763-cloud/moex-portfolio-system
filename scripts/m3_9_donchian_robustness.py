#!/usr/bin/env python3
"""M3.9 Donchian parameter and transaction-cost robustness; research only."""
from __future__ import annotations
import json, math, sys
from datetime import date
from pathlib import Path
try:
    from m3_7_strategy_discovery import load_clean_histories, MAX_HOLDINGS, MAX_WEIGHT
    from m3_portfolio import common_panel, calc_metrics
except ImportError:
    from scripts.m3_7_strategy_discovery import load_clean_histories, MAX_HOLDINGS, MAX_WEIGHT
    from scripts.m3_portfolio import common_panel, calc_metrics

PERIODS = (15, 20, 25, 30, 40, 55, 70)
COST_SCENARIOS_BPS = (5, 10, 20, 30, 40)
MIN_COMMON_DATES = 300


def donchian_score(closes, idx, period):
    if idx < period or closes[idx] <= 0:
        return None
    prior_high = max(closes[idx-period:idx])
    return closes[idx] / prior_high - 1 if closes[idx] > prior_high else None


def build_donchian_targets(histories, symbols, indexes, day, period):
    ranked = []
    for symbol in symbols:
        idx = indexes[symbol].get(day)
        if idx is None:
            continue
        closes = [float(b["close"]) for b in histories[symbol]]
        score = donchian_score(closes, idx, period)
        if score is not None and math.isfinite(score):
            ranked.append((score, symbol))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    selected = [s for _, s in ranked[:MAX_HOLDINGS]]
    if not selected:
        return {}
    weight = min(MAX_WEIGHT, 1.0 / len(selected))
    return {s: weight for s in selected}


def turnover(target, previous, symbols):
    return sum(abs(target.get(s, 0.0)-previous.get(s, 0.0)) for s in symbols)


def evaluate_window(dates, prices, histories, symbols, indexes, start, end, period, cost_bps):
    returns, turnovers, holdings = [], [], []
    previous = {}
    cost_rate = cost_bps / 10000.0
    for i in range(start, min(end, len(dates)-1)):
        day, next_day = dates[i], dates[i+1]
        target = build_donchian_targets(histories, symbols, indexes, day, period)
        gross = sum(w * (prices[s][next_day]/prices[s][day]-1)
                    for s, w in target.items())
        traded = turnover(target, previous, symbols)
        returns.append(gross - traded * cost_rate)
        turnovers.append(traded)
        holdings.append(len(target))
        previous = target
    return calc_metrics(returns, turnovers, holdings)


def run_experiment(histories):
    symbols = sorted(histories)
    dates, prices = common_panel(histories)
    if len(dates) < MIN_COMMON_DATES:
        raise RuntimeError(f"Need >= {MIN_COMMON_DATES} common dates; got {len(dates)}")
    indexes = {s: {b["date"]: i for i,b in enumerate(histories[s])} for s in symbols}
    windows = []
    for wi in range(3):
        start, end = len(dates)*wi//3, len(dates)*(wi+1)//3
        window = {"window": wi+1, "start": dates[start],
                  "end": dates[min(end, len(dates)-1)], "periods": {}}
        for period in PERIODS:
            cost_results = {}
            for bps in COST_SCENARIOS_BPS:
                cost_results[str(bps)] = evaluate_window(
                    dates, prices, histories, symbols, indexes, start, end, period, bps)
            window["periods"][str(period)] = cost_results
        windows.append(window)
    summary = {}
    for period in PERIODS:
        for bps in COST_SCENARIOS_BPS:
            metrics = [w["periods"][str(period)][str(bps)] for w in windows]
            key = f"donchian_{period}_cost_{bps}bps"
            summary[key] = {
                "period": period, "cost_bps_per_100pct_turnover": bps,
                "positive_windows": sum(m["total_return"] > 0 for m in metrics),
                "mean_window_return": round(sum(m["total_return"] for m in metrics)/len(metrics), 6),
                "mean_window_sharpe": round(sum(m["sharpe"] for m in metrics)/len(metrics), 4),
                "worst_window_drawdown": round(min(m["max_drawdown"] for m in metrics), 6),
                "window_returns": [m["total_return"] for m in metrics],
            }
    return {"calendar":{"start":dates[0],"end":dates[-1],"common_dates":len(dates)},
            "universe":{"count":len(symbols),"symbols":symbols},
            "windows":windows,"robustness_summary":summary}


def main():
    histories, quality = load_clean_histories()
    if len(histories) < 3:
        raise RuntimeError("Need at least 3 clean histories for M3.9")
    result = run_experiment(histories)
    report = {
        "run_date": date.today().isoformat(),
        "source": "public MOEX ISS daily candles",
        "research_only": True, "read_only": True, "execution_enabled": False,
        "method": {
            "question": "Does the Donchian breakout result survive a fixed parameter grid and higher transaction costs?",
            "periods": list(PERIODS),
            "cost_scenarios_bps_per_100pct_turnover": list(COST_SCENARIOS_BPS),
            "portfolio": "Up to 10 positive breakout names, cross-sectionally ranked, equal weight, maximum 10% per name; remaining balance stays cash.",
            "timing": "Signal at close t; return from close t to close t+1. Three chronological non-overlapping windows; each starts flat.",
            "no_parameter_optimization": "All periods and costs are reported; no best period is selected or promoted.",
            "cost_interpretation": "Cost in basis points applied to absolute portfolio weight turnover; 10 bps reproduces the M3.7 base fee plus slippage assumption."
        },
        "quality_audit": {s: {"status": q["status"], "event_count": q["event_count"]} for s,q in quality.items()},
        "limitations": [
            "This is parameter and cost sensitivity on the same historical sample, not genuinely new future data.",
            "Seven periods and five cost levels are a robustness grid, not a guarantee against data-mining.",
            "Bounded quality-approved share sample; not the full MOEX catalogue.",
            "Raw prices; corporate actions and dividends are not verified.",
            "No taxes, market impact, financing or cash yield modeled.",
            "Close-based historical simulation is not paper trading or a live-ready strategy."
        ],
        **result
    }
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m3_9_donchian_robustness.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("M3.9 ROBUSTNESS:", json.dumps({
        k: {"positive_windows": v["positive_windows"],
            "mean_window_return": v["mean_window_return"],
            "mean_window_sharpe": v["mean_window_sharpe"]}
        for k,v in report["robustness_summary"].items()}, ensure_ascii=False))
    print("M3.9 RESULT: PASS — Donchian parameter/cost robustness completed")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"M3.9 FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
