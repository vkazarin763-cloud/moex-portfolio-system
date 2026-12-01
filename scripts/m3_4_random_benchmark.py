#!/usr/bin/env python3
"""M3.4 Monte Carlo random-portfolio benchmark; research-only."""
from __future__ import annotations
import json, math, random, sys
from pathlib import Path
from datetime import date
try:
    from m3_portfolio import common_panel, calc_metrics, target_weights, COST_RATE, load_clean_histories
    from m3_3_adaptive import market_state
except ImportError:
    from scripts.m3_portfolio import common_panel, calc_metrics, target_weights, COST_RATE, load_clean_histories
    from scripts.m3_3_adaptive import market_state

DEFAULT_RUNS = 1000
SEED = 34001


def candidate_targets(histories, start, end, mode):
    symbols = sorted(histories)
    dates, prices = common_panel(histories)
    indexes = {s: {b["date"]: i for i, b in enumerate(histories[s])} for s in symbols}
    rows = []
    for i in range(start, min(end, len(dates)-1)):
        day = dates[i]
        base = target_weights(symbols, histories, indexes, day)
        breadth, vol_by_symbol, median_vol = market_state(histories, indexes, symbols, day)
        target = dict(base)
        if mode == "breadth_55" and (breadth is None or breadth < 0.55):
            target = {}
        elif mode == "breadth_volatility":
            if breadth is None or breadth < 0.55:
                target = {}
            else:
                target = {s:w for s,w in target.items()
                          if s in vol_by_symbol and median_vol is not None
                          and vol_by_symbol[s] <= median_vol}
        rows.append((day, dates[i+1], target))
    return rows, prices


def returns_for_targets(rows, prices, targets):
    previous = {}
    returns, turnovers, holdings, exposures = [], [], [], []
    for (day, next_day, _), target in zip(rows, targets):
        # Only names held today or yesterday can contribute to turnover;
        # only current holdings contribute to gross return.
        turnover = sum(abs(target.get(s,0.0)-previous.get(s,0.0))
                       for s in target.keys() | previous.keys())
        gross = sum(w*(prices[s][next_day]/prices[s][day]-1)
                    for s,w in target.items())
        returns.append(gross-turnover*COST_RATE)
        turnovers.append(turnover)
        holdings.append(len(target))
        exposures.append(sum(target.values()))
        previous = target
    m = calc_metrics(returns, turnovers, holdings)
    m["average_gross_exposure"] = round(sum(exposures)/len(exposures), 6) if exposures else 0
    m["time_in_market_pct"] = round(100*sum(x > 0 for x in exposures)/len(exposures), 3) if exposures else 0
    return m, returns


def random_targets(rows, symbols, rng):
    result = []
    for _, _, candidate in rows:
        count = len(candidate)
        exposure = sum(candidate.values())
        if count == 0 or exposure <= 0:
            result.append({})
            continue
        chosen = rng.sample(symbols, min(count, len(symbols)))
        weight = exposure / len(chosen)
        result.append({s: weight for s in chosen})
    return result


def percentile(values, p):
    xs = sorted(values)
    if not xs:
        return None
    pos = (len(xs)-1)*p
    lo, hi = math.floor(pos), math.ceil(pos)
    return round(xs[lo] + (xs[hi]-xs[lo])*(pos-lo), 6)


def summarize_random(metrics):
    keys = ("total_return", "cagr", "max_drawdown", "sharpe",
            "average_gross_exposure", "time_in_market_pct")
    out = {}
    for key in keys:
        vals = [m[key] for m in metrics]
        out[key] = {"p05": percentile(vals,.05), "median": percentile(vals,.5),
                    "mean": round(sum(vals)/len(vals),6), "p95": percentile(vals,.95)}
    return out


def run_experiment(histories, runs=DEFAULT_RUNS, seed=SEED):
    symbols = sorted(histories)
    dates, _ = common_panel(histories)
    n = len(dates)
    if n < 300:
        raise RuntimeError(f"Need >=300 common dates; got {n}")
    windows = [(n*k//3, n*(k+1)//3) for k in range(3)]
    modes = ("baseline", "breadth_55", "breadth_volatility")
    report = {"monte_carlo_runs": runs, "seed": seed, "universe_count": len(symbols),
              "calendar": {"start": dates[0], "end": dates[-1], "common_dates": n},
              "comparison_design": "Each random portfolio is matched day-by-day to the strategy's number of holdings and gross exposure. Holdings are sampled uniformly without replacement from the same clean universe. Equal weights preserve the strategy's daily gross exposure; the same close-to-close returns and turnover costs apply. Each of three chronological windows starts flat. Random choices use fixed seed for reproducibility.",
              "aggregate_oos": {}, "windows": []}
    prepared = {
        mode: [candidate_targets(histories, start, end, mode) for start, end in windows]
        for mode in modes
    }
    for mode in modes:
        per_window = []
        all_returns, all_turnovers, all_holdings, all_exposures = [], [], [], []
        for wi, (start, end) in enumerate(windows, 1):
            rows, prices = prepared[mode][wi-1]
            candidate_targets_list = [x[2] for x in rows]
            cand_metrics, cand_returns = returns_for_targets(rows, prices, candidate_targets_list)
            previous_candidate = {}
            for (_, next_day, _), target in zip(rows, candidate_targets_list):
                day = rows[len(all_returns)][0] if False else None
                all_turnovers.append(sum(abs(target.get(sym,0.0)-previous_candidate.get(sym,0.0)) for sym in symbols))
                all_holdings.append(sum(w > 0 for w in target.values()))
                all_exposures.append(sum(target.values()))
                previous_candidate = target
            random_metrics = []
            for run in range(runs):
                rng = random.Random(seed + wi*100000 + run*100 + modes.index(mode))
                targets = random_targets(rows, symbols, rng)
                rm, _ = returns_for_targets(rows, prices, targets)
                random_metrics.append(rm)
            returns = [m["total_return"] for m in random_metrics]
            sharpe = [m["sharpe"] for m in random_metrics]
            dd = [m["max_drawdown"] for m in random_metrics]
            per_window.append({"window": wi, "start": rows[0][0], "end": rows[-1][1],
                "strategy": cand_metrics,
                "random_distribution": summarize_random(random_metrics),
                "random_at_least_as_good": {
                    "total_return_pct": round(100*sum(x >= cand_metrics["total_return"] for x in returns)/runs,2),
                    "sharpe_pct": round(100*sum(x >= cand_metrics["sharpe"] for x in sharpe)/runs,2),
                    "drawdown_pct": round(100*sum(x >= cand_metrics["max_drawdown"] for x in dd)/runs,2)
                }})
            all_returns.extend(cand_returns)
        # Aggregate candidate metrics concatenate OOS returns, with each window reset for turnover.
        aggregate_candidate = calc_metrics(all_returns, all_turnovers, all_holdings)
        aggregate_candidate['average_gross_exposure'] = round(sum(all_exposures)/len(all_exposures),6)
        aggregate_candidate['time_in_market_pct'] = round(100*sum(x>0 for x in all_exposures)/len(all_exposures),3)
        # Reconstruct the random aggregate distribution by concatenating window return streams.
        # For aggregate distribution, rerun each seed across the same three windows.
        aggregate_random = []
        for run in range(runs):
            combined_returns, combined_turnover, combined_holdings, combined_exposure = [], [], [], []
            for wi, (start, end) in enumerate(windows, 1):
                rows, prices = prepared[mode][wi-1]
                rng = random.Random(seed + wi*100000 + run*100 + modes.index(mode))
                targets = random_targets(rows, symbols, rng)
                previous = {}
                for j, target in enumerate(targets):
                    day, next_day, _ = rows[j]
                    turnover = sum(abs(target.get(s,0.0)-previous.get(s,0.0))
                                   for s in target.keys() | previous.keys())
                    gross = sum(w*(prices[s][next_day]/prices[s][day]-1)
                                for s,w in target.items())
                    combined_returns.append(gross-turnover*COST_RATE)
                    combined_turnover.append(turnover)
                    combined_holdings.append(len(target))
                    combined_exposure.append(sum(target.values()))
                    previous = target
            rm = calc_metrics(combined_returns, combined_turnover, combined_holdings)
            rm["average_gross_exposure"] = round(sum(combined_exposure)/len(combined_exposure),6)
            rm["time_in_market_pct"] = round(100*sum(x>0 for x in combined_exposure)/len(combined_exposure),3)
            aggregate_random.append(rm)
        aggregate_candidate["average_gross_exposure"] = round(
            sum(x["strategy"]["average_gross_exposure"]*len(range(*windows[i])) for i,x in enumerate(per_window))
            / sum(len(range(*w)) for w in windows),6)
        aggregate_candidate["time_in_market_pct"] = round(
            100*sum(x["strategy"]["time_in_market_pct"]*len(range(*windows[i]))/100 for i,x in enumerate(per_window))
            / sum(len(range(*w)) for w in windows),3)
        random_returns = [m["total_return"] for m in aggregate_random]
        random_sharpes = [m["sharpe"] for m in aggregate_random]
        report["aggregate_oos"][mode] = {
            "strategy": aggregate_candidate,
            "random_distribution": summarize_random(aggregate_random),
            "random_at_least_as_good": {
                "total_return_pct": round(100*sum(x >= aggregate_candidate["total_return"] for x in random_returns)/runs,2),
                "sharpe_pct": round(100*sum(x >= aggregate_candidate["sharpe"] for x in random_sharpes)/runs,2)
            },
            "windows": per_window
        }
    return report


def main():
    histories, _ = load_clean_histories()
    if len(histories) < 3:
        raise RuntimeError("Need at least 3 clean histories for M3.4")
    report = run_experiment(histories)
    report.update({"run_date": date.today().isoformat(), "research_only": True,
                   "execution_enabled": False, "source": "public MOEX ISS daily candles",
                   "limitations": ["Random portfolios are matched to strategy gross exposure and holding count, but random stock selection does not reproduce the strategy's signal logic.",
                   "Equal weighting within each random portfolio is a controlled benchmark; it may differ from the strategy's exact per-name weights.",
                   "Only the existing 31-instrument quality-approved sample is tested.",
                   "Raw prices; corporate actions and dividends remain unverified.",
                   "Monte Carlo comparison is a diagnostic, not proof of future profitability."]})
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m3_4_random_benchmark.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    print("M3.4 RESULT: PASS")
if __name__ == "__main__":
    try: main()
    except Exception as exc:
        print(f"M3.4 FAIL: {type(exc).__name__}: {exc}",file=sys.stderr)
        raise
