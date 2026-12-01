#!/usr/bin/env python3
"""M3.6 Monte Carlo benchmark for hypothetical SHORT portfolios; research only."""
from __future__ import annotations
import json, random, sys
from datetime import date
from pathlib import Path
try:
    from m3_5_short_research import load_clean_histories, signal_candidates, build_targets, evaluate_targets, BORROW_RATES
    from m3_portfolio import common_panel, COST_RATE, calc_metrics
except ImportError:
    from scripts.m3_5_short_research import load_clean_histories, signal_candidates, build_targets, evaluate_targets, BORROW_RATES
    from scripts.m3_portfolio import common_panel, COST_RATE, calc_metrics

RUNS = 1000
SEED = 36001
TURNOVER_CANDIDATES = 12


def turnover_between(target, previous):
    return sum(abs(target.get(s, 0.0) - previous.get(s, 0.0))
               for s in target.keys() | previous.keys())


def strategy_rows(histories, start, end):
    symbols = sorted(histories)
    dates, prices = common_panel(histories)
    indexes = {s: {b["date"]: i for i, b in enumerate(histories[s])} for s in symbols}
    rows, targets = [], []
    for i in range(start, min(end, len(dates) - 1)):
        day, next_day = dates[i], dates[i + 1]
        _, shorts = signal_candidates(symbols, histories, indexes, day)
        target = build_targets([], shorts, "short_only")
        rows.append((day, next_day))
        targets.append(target)
    return rows, prices, targets, symbols


def make_random_targets(strategy_targets, symbols, rng):
    """Random names, matched to daily short count, gross exposure and target turnover."""
    result, previous = [], {}
    abs_errors, close_matches = [], 0
    for target in strategy_targets:
        count = len(target)
        exposure = sum(-w for w in target.values() if w < 0)
        desired_turnover = turnover_between(target, strategy_previous_placeholder) if False else None
        # The target strategy turnover is supplied separately below.
        result.append((count, exposure))
    raise AssertionError("use matched_random_path")


def matched_random_path(strategy_targets, symbols, rng):
    result, previous_random, previous_strategy = [], {}, {}
    abs_errors, close_matches = [], 0
    for strategy_target in strategy_targets:
        count = len(strategy_target)
        exposure = sum(-w for w in strategy_target.values() if w < 0)
        desired_turnover = turnover_between(strategy_target, previous_strategy)
        if count == 0 or exposure <= 0:
            chosen = {}
        else:
            weight = -exposure / count
            best, best_error = None, float("inf")
            for _ in range(TURNOVER_CANDIDATES):
                names = rng.sample(symbols, count)
                candidate = {s: weight for s in names}
                err = abs(turnover_between(candidate, previous_random) - desired_turnover)
                if err < best_error:
                    best, best_error = candidate, err
            chosen = best or {}
        actual_turnover = turnover_between(chosen, previous_random)
        abs_errors.append(abs(actual_turnover - desired_turnover))
        if abs(actual_turnover - desired_turnover) <= 0.02:
            close_matches += 1
        result.append(chosen)
        previous_random = chosen
        previous_strategy = strategy_target
    return result, (sum(abs_errors) / len(abs_errors) if abs_errors else 0.0), (close_matches / len(abs_errors) if abs_errors else 0.0)


def path_metrics(rows, prices, targets, rate):
    metrics, returns, turnovers, holdings = evaluate_targets(rows, prices, targets, rate)
    return metrics, returns, turnovers, holdings


def percentile(values, p):
    xs = sorted(values)
    if not xs:
        return None
    pos = (len(xs) - 1) * p
    lo, hi = int(pos), int(pos + 0.999999999)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (pos - lo), 6)


def distribution(metrics):
    keys = ("total_return", "cagr", "max_drawdown", "sharpe", "average_daily_turnover", "average_holdings")
    return {key: {"p05": percentile([m[key] for m in metrics], .05),
                  "median": percentile([m[key] for m in metrics], .5),
                  "mean": round(sum(m[key] for m in metrics) / len(metrics), 6),
                  "p95": percentile([m[key] for m in metrics], .95)}
            for key in keys}


def run_experiment(histories, runs=RUNS, seed=SEED):
    symbols = sorted(histories)
    dates, _ = common_panel(histories)
    n = len(dates)
    if n < 300:
        raise RuntimeError(f"Need >=300 common dates; got {n}")
    windows = [(n*k//3, n*(k+1)//3) for k in range(3)]
    report = {
        "monte_carlo_runs": runs, "seed": seed, "turnover_candidate_portfolios_per_day": TURNOVER_CANDIDATES,
        "universe_count": len(symbols),
        "calendar": {"start": dates[0], "end": dates[-1], "common_dates": n},
        "comparison_design": (
            "For each OOS day, random short portfolios match the strategy's number of short holdings "
            "and total short gross exposure. Among 12 uniformly sampled candidate portfolios, select "
            "the one whose turnover is closest to the strategy's turnover for that day. Equal negative "
            "weights, same close-to-close returns, transaction costs and illustrative borrow rates. "
            "Each chronological window starts flat. This controls turnover approximately, not exactly."
        ),
        "aggregate_oos": {}, "windows": []
    }
    for wi, (start, end) in enumerate(windows, 1):
        rows, prices, strategy_targets, _ = strategy_rows(histories, start, end)
        if not rows:
            raise RuntimeError(f"Empty OOS window {wi}")
        window = {"window": wi, "start": rows[0][0], "end": rows[-1][1], "borrow_scenarios": {}}
        for rate in BORROW_RATES:
            strat_metrics, strat_returns, strat_turnovers, strat_holdings = path_metrics(rows, prices, strategy_targets, rate)
            random_metrics = []
            all_match_errors, all_match_rates = [], []
            for run in range(runs):
                rng = random.Random(seed + wi * 100000 + run)
                random_targets, avg_err, match_rate = matched_random_path(strategy_targets, sorted(histories), rng)
                rm, _, _, _ = path_metrics(rows, prices, random_targets, rate)
                random_metrics.append(rm)
                all_match_errors.append(avg_err)
                all_match_rates.append(match_rate)
            r_returns = [m["total_return"] for m in random_metrics]
            r_sharpes = [m["sharpe"] for m in random_metrics]
            window["borrow_scenarios"][f"borrow_{int(rate*100)}pct"] = {
                "strategy": strat_metrics,
                "random_distribution": distribution(random_metrics),
                "random_at_least_as_good": {
                    "total_return_pct": round(100 * sum(x >= strat_metrics["total_return"] for x in r_returns) / runs, 2),
                    "sharpe_pct": round(100 * sum(x >= strat_metrics["sharpe"] for x in r_sharpes) / runs, 2)
                },
                "turnover_matching": {
                    "mean_absolute_daily_turnover_error": round(sum(all_match_errors) / runs, 6),
                    "share_days_within_0_02_turnover": round(100 * sum(all_match_rates) / runs, 2)
                }
            }
        report["windows"].append(window)
    for rate in BORROW_RATES:
        key = f"borrow_{int(rate*100)}pct"
        strategy_returns, strategy_turnovers, strategy_holdings = [], [], []
        random_aggregate = []
        for run in range(runs):
            combined_returns, combined_turnovers, combined_holdings = [], [], []
            for wi, (start, end) in enumerate(windows, 1):
                rows, prices, strategy_targets, _ = strategy_rows(histories, start, end)
                sm, sr, st, sh = path_metrics(rows, prices, strategy_targets, rate)
                if run == 0:
                    strategy_returns.extend(sr); strategy_turnovers.extend(st); strategy_holdings.extend(sh)
                rng = random.Random(seed + wi * 100000 + run)
                random_targets, _, _ = matched_random_path(strategy_targets, sorted(histories), rng)
                _, rr, rt, rh = path_metrics(rows, prices, random_targets, rate)
                combined_returns.extend(rr); combined_turnovers.extend(rt); combined_holdings.extend(rh)
            random_aggregate.append(calc_metrics(combined_returns, combined_turnovers, combined_holdings))
        strat_aggregate = calc_metrics(strategy_returns, strategy_turnovers, strategy_holdings)
        rr = [m["total_return"] for m in random_aggregate]
        rs = [m["sharpe"] for m in random_aggregate]
        report["aggregate_oos"][key] = {
            "strategy": strat_aggregate,
            "random_distribution": distribution(random_aggregate),
            "random_at_least_as_good": {
                "total_return_pct": round(100 * sum(x >= strat_aggregate["total_return"] for x in rr) / runs, 2),
                "sharpe_pct": round(100 * sum(x >= strat_aggregate["sharpe"] for x in rs) / runs, 2)
            }
        }
    return report


def main():
    histories, _ = load_clean_histories()
    if len(histories) < 3:
        raise RuntimeError("Need at least 3 clean histories for M3.6")
    report = run_experiment(histories)
    report.update({
        "run_date": date.today().isoformat(), "source": "public MOEX ISS daily candles",
        "research_only": True, "read_only": True, "execution_enabled": False,
        "limitations": [
            "SHORT is hypothetical; stock borrow availability, recalls, margin and broker fees are not verified.",
            "Borrow rates are illustrative (5%, 15%, 30%); dividends owed on borrowed shares and taxes are not modeled.",
            "Random portfolios are selected uniformly; turnover is matched approximately by choosing among 12 candidates, not exactly.",
            "Equal weights within random portfolios may differ from strategy per-name weights.",
            "Raw prices; corporate actions and dividend adjustments are unverified.",
            "The tested universe is limited to the existing quality-approved M3 sample.",
            "Monte Carlo is a diagnostic benchmark, not proof of future profitability."
        ]
    })
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m3_6_short_random_benchmark.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("M3.6 AGGREGATE:", json.dumps(report["aggregate_oos"], ensure_ascii=False))
    print("M3.6 RESULT: PASS — SHORT Monte Carlo benchmark completed")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"M3.6 FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
