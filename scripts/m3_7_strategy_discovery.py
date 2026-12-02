#!/usr/bin/env python3
"""M3.7 long-only strategy discovery grid; public MOEX ISS data, research only."""
from __future__ import annotations
import csv, json, math, sys
from datetime import date
from pathlib import Path
try:
    from m3_portfolio import MAX_INSTRUMENTS, MIN_BARS, FEE_BPS, SLIPPAGE_BPS, audit_price_data, load_candidates, load_history, common_panel, calc_metrics, COST_RATE
except ImportError:
    from scripts.m3_portfolio import MAX_INSTRUMENTS, MIN_BARS, FEE_BPS, SLIPPAGE_BPS, audit_price_data, load_candidates, load_history, common_panel, calc_metrics, COST_RATE

MAX_HOLDINGS = 10
MAX_WEIGHT = 0.10
CANDIDATES = ("donchian_20", "donchian_55", "momentum_20", "momentum_60",
              "momentum_120", "sma_20_50", "sma_50_100",
              "vol_adjusted_momentum_60", "mean_reversion_20")
MIN_COMMON_DATES = 300


def load_clean_histories():
    histories, quality = {}, {}
    for item in load_candidates()[:MAX_INSTRUMENTS]:
        bars = load_history(item)
        if len(bars) < MIN_BARS:
            continue
        audit = audit_price_data(item["symbol"], bars)
        quality[item["symbol"]] = audit
        if audit["status"] == "no_flags":
            histories[item["symbol"]] = bars
            print(f"M3.7 INCLUDE {item['symbol']}: {len(bars)} bars")
    return histories, quality


def mean(values):
    return sum(values) / len(values) if values else 0.0


def score_candidate(bars, idx, candidate):
    closes = [float(b["close"]) for b in bars]
    price = closes[idx]
    if price <= 0:
        return None
    if candidate.startswith("donchian_"):
        period = int(candidate.split("_")[1])
        if idx < period:
            return None
        prior_high = max(closes[idx-period:idx])
        return (price / prior_high - 1) if price > prior_high else None
    if candidate.startswith("momentum_"):
        period = int(candidate.split("_")[1])
        if idx < period:
            return None
        value = price / closes[idx-period] - 1
        return value if value > 0 else None
    if candidate.startswith("sma_"):
        _, fast, slow = candidate.split("_")
        fast, slow = int(fast), int(slow)
        if idx + 1 < slow:
            return None
        fast_avg = mean(closes[idx-fast+1:idx+1])
        slow_avg = mean(closes[idx-slow+1:idx+1])
        if price > fast_avg > slow_avg:
            return price / closes[idx-20] - 1 if idx >= 20 else None
        return None
    if candidate == "vol_adjusted_momentum_60":
        if idx < 60:
            return None
        momentum = price / closes[idx-60] - 1
        daily = [closes[j] / closes[j-1] - 1 for j in range(idx-19, idx+1)]
        volatility = math.sqrt(mean([(x-mean(daily))**2 for x in daily]))
        return momentum / volatility if momentum > 0 and volatility > 0 else None
    if candidate == "mean_reversion_20":
        if idx < 20:
            return None
        sample = closes[idx-19:idx+1]
        avg = mean(sample)
        sd = math.sqrt(mean([(x-avg)**2 for x in sample]))
        z = (price-avg)/sd if sd > 0 else 0.0
        return -z if z <= -1.5 else None
    raise ValueError(f"Unknown candidate: {candidate}")


def build_targets(histories, symbols, indexes, day, candidate, max_holdings=MAX_HOLDINGS):
    ranked = []
    for symbol in symbols:
        idx = indexes[symbol].get(day)
        if idx is None:
            continue
        score = score_candidate(histories[symbol], idx, candidate)
        if score is not None and math.isfinite(score):
            ranked.append((score, symbol))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    selected = [symbol for _, symbol in ranked[:max_holdings]]
    if not selected:
        return {}
    weight = min(MAX_WEIGHT, 1.0 / len(selected))
    return {symbol: weight for symbol in selected}


def buy_hold_step(weights, asset_returns):
    """Apply returns to fixed-share holdings and return drifted weights."""
    portfolio_return = sum(weights[s] * asset_returns[s] for s in weights)
    denominator = 1.0 + portfolio_return
    if denominator <= 0:
        raise RuntimeError("Buy-and-hold benchmark equity became non-positive")
    updated = {s: weights[s] * (1.0 + asset_returns[s]) / denominator for s in weights}
    return portfolio_return, updated


def evaluate_window(dates, prices, histories, symbols, indexes, start, end, candidate):
    rows, targets = [], []
    for i in range(start, min(end, len(dates)-1)):
        day, next_day = dates[i], dates[i+1]
        rows.append((day, next_day))
        targets.append(build_targets(histories, symbols, indexes, day, candidate))
    returns, turnovers, holdings = [], [], []
    benchmark_returns, previous = [], {}
    benchmark_weights = {s: 1.0 / len(symbols) for s in symbols}
    for (day, next_day), target in zip(rows, targets):
        turnover = sum(abs(target.get(s, 0.0)-previous.get(s, 0.0)) for s in symbols)
        gross = sum(target.get(s, 0.0)*(prices[s][next_day]/prices[s][day]-1) for s in symbols)
        asset_returns = {s: prices[s][next_day]/prices[s][day]-1 for s in symbols}
        benchmark, benchmark_weights = buy_hold_step(benchmark_weights, asset_returns)
        returns.append(gross-turnover*COST_RATE)
        benchmark_returns.append(benchmark-(COST_RATE if not benchmark_returns else 0.0))
        turnovers.append(turnover)
        holdings.append(len(target))
        previous = target
    return {
        "strategy": calc_metrics(returns, turnovers, holdings),
        "equal_weight_buy_hold": calc_metrics(benchmark_returns, [0.0]*len(benchmark_returns), [len(symbols)]*len(benchmark_returns)),
    }


def run_experiment(histories):
    symbols = sorted(histories)
    dates, prices = common_panel(histories)
    if len(dates) < MIN_COMMON_DATES:
        raise RuntimeError(f"Need >= {MIN_COMMON_DATES} common dates; got {len(dates)}")
    indexes = {s: {bar["date"]: i for i, bar in enumerate(histories[s])} for s in symbols}
    windows, aggregate = [], {name: [] for name in CANDIDATES}
    for wi in range(3):
        start, end = len(dates)*wi//3, len(dates)*(wi+1)//3
        window = {"window": wi+1, "start": dates[start], "end": dates[min(end, len(dates)-1)], "candidates": {}}
        for name in CANDIDATES:
            result = evaluate_window(dates, prices, histories, symbols, indexes, start, end, name)
            window["candidates"][name] = result
            aggregate[name].append(result)
        windows.append(window)
    summary = {}
    for name, results in aggregate.items():
        strategy = [r["strategy"] for r in results]
        benchmark = [r["equal_weight_buy_hold"] for r in results]
        summary[name] = {
            "windows_positive": sum(m["total_return"] > 0 for m in strategy),
            "windows_beating_buy_hold": sum(m["total_return"] > b["total_return"] for m,b in zip(strategy,benchmark)),
            "mean_window_return": round(mean([m["total_return"] for m in strategy]),6),
            "mean_window_sharpe": round(mean([m["sharpe"] for m in strategy]),4),
            "worst_window_drawdown": round(min(m["max_drawdown"] for m in strategy),6),
            "window_results": results,
        }
    return {"calendar":{"start":dates[0],"end":dates[-1],"common_dates":len(dates)},
            "universe":{"count":len(symbols),"symbols":symbols},
            "candidate_summary":summary,"windows":windows}


def main():
    histories, quality = load_clean_histories()
    if len(histories) < 3:
        raise RuntimeError(f"Only {len(histories)} clean histories; need at least 3")
    result = run_experiment(histories)
    report = {
        "run_date":date.today().isoformat(),"source":"public MOEX ISS daily candles",
        "research_only":True,"read_only":True,"execution_enabled":False,
        "method":{
            "candidates":list(CANDIDATES),
            "selection":"Up to 10 positive-signal names ranked cross-sectionally; equal weight; max 10% per name; uninvested balance remains cash.",
            "timing":"Signal at close t; simulated return close t to close t+1. Three chronological non-overlapping windows; each starts flat.",
            "costs":{"fee_bps":FEE_BPS,"slippage_bps":SLIPPAGE_BPS,"applied_to":"absolute portfolio weight turnover"},
            "benchmark":"Equal-weight buy-and-hold of the same clean sample: equal initial weights are held as fixed shares and allowed to drift; reset at each window. Initial entry cost is charged once.",
            "selection_warning":"This is a discovery grid. No candidate is promoted based on aggregate results; inspect all three windows and compare with benchmark."
        },
        "quality_audit":{s:{"status":q["status"],"event_count":q["event_count"]} for s,q in quality.items()},
        "limitations":[
            "Bounded existing M3 quality-approved share sample, not the full MOEX catalogue.",
            "Raw prices; corporate actions and dividends are not verified.",
            "No taxes, market impact, financing, borrow or cash yield modeled.",
            "Daily close-based simulation is not paper trading or a live-ready strategy.",
            "Multiple candidate testing creates selection bias; independent future validation is required."
        ],
        **result
    }
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m3_7_strategy_discovery.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    fields=["candidate","windows_positive","windows_beating_buy_hold","mean_window_return","mean_window_sharpe","worst_window_drawdown"]
    with Path("reports/m3_7_strategy_discovery_summary.csv").open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=fields); writer.writeheader()
        for name,metrics in report["candidate_summary"].items():
            writer.writerow({"candidate":name,**{k:metrics[k] for k in fields[1:]}})
    print("M3.7 SUMMARY:",json.dumps({k:{x:v for x,v in m.items() if x!="window_results"} for k,m in report["candidate_summary"].items()},ensure_ascii=False))
    print("M3.7 RESULT: PASS — strategy discovery grid completed")


if __name__=="__main__":
    try: main()
    except Exception as exc:
        print(f"M3.7 FAIL: {type(exc).__name__}: {exc}",file=sys.stderr)
        raise
