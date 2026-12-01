#!/usr/bin/env python3
"""M3.6 Monte Carlo benchmark for hypothetical SHORT portfolios; research only."""
from __future__ import annotations
import json, random, sys
from datetime import date
from pathlib import Path
try:
    from m3_5_short_research import load_clean_histories, signal_candidates, build_targets, evaluate_targets, BORROW_RATES
    from m3_portfolio import common_panel, calc_metrics
except ImportError:
    from scripts.m3_5_short_research import load_clean_histories, signal_candidates, build_targets, evaluate_targets, BORROW_RATES
    from scripts.m3_portfolio import common_panel, calc_metrics

RUNS = 1000
SEED = 36001


def turnover_between(target, previous):
    return sum(abs(target.get(s, 0.0) - previous.get(s, 0.0))
               for s in target.keys() | previous.keys())


def strategy_rows(histories, start, end, dates, prices, symbols, indexes):
    rows, targets = [], []
    for i in range(start, min(end, len(dates) - 1)):
        day, next_day = dates[i], dates[i + 1]
        _, shorts = signal_candidates(symbols, histories, indexes, day)
        targets.append(build_targets([], shorts, "short_only"))
        rows.append((day, next_day))
    return rows, targets


def matched_random_path(strategy_targets, symbols, rng):
    """Build random portfolios with exact count/exposure and closest feasible turnover.

    The next portfolio retains a randomly selected subset of the previous random
    holdings. The number retained is chosen from the feasible overlap counts to
    minimize the difference from the strategy's turnover. This preserves random
    stock selection while avoiding daily full reshuffles.
    """
    result, previous_random, previous_strategy = [], {}, {}
    abs_errors, close_matches = [], 0
    universe = tuple(sorted(symbols))
    for strategy_target in strategy_targets:
        count = len(strategy_target)
        exposure = sum(-w for w in strategy_target.values() if w < 0)
        desired_turnover = turnover_between(strategy_target, previous_strategy)
        if count == 0 or exposure <= 0:
            chosen = {}
        else:
            weight = -exposure / count
            previous_names = tuple(previous_random)
            min_overlap = max(0, len(previous_names) + count - len(universe))
            max_overlap = min(len(previous_names), count)
            feasible = []
            for overlap in range(min_overlap, max_overlap + 1):
                exits = len(previous_names) - overlap
                entries = count - overlap
                turnover = (
                    overlap * abs(weight - (sum(-w for w in previous_random.values()) / len(previous_names)
                                             if previous_names else 0.0))
                    + exits * (sum(-w for w in previous_random.values()) / len(previous_names)
                               if previous_names else 0.0)
                    + entries * weight
                )
                feasible.append((abs(turnover - desired_turnover), overlap))
            best_error = min(item[0] for item in feasible)
            best_overlaps = [overlap for error, overlap in feasible if abs(error - best_error) < 1e-12]
            overlap = rng.choice(best_overlaps)
            retained = set(rng.sample(previous_names, overlap)) if overlap else set()
            available = [s for s in universe if s not in retained]
            entrants = rng.sample(available, count - overlap)
            chosen = {s: weight for s in retained | set(entrants)}
            chosen = {s: -w for s, w in chosen.items()}
        actual = turnover_between(chosen, previous_random)
        abs_errors.append(abs(actual - desired_turnover))
        close_matches += int(abs(actual - desired_turnover) <= 0.02)
        result.append(chosen)
        previous_random, previous_strategy = chosen, strategy_target
    mean_error = sum(abs_errors) / len(abs_errors) if abs_errors else 0.0
    close_share = close_matches / len(abs_errors) if abs_errors else 0.0
    return result, mean_error, close_share

def path_metrics(rows, prices, targets, rate):
    return evaluate_targets(rows, prices, targets, rate)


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
    dates, prices = common_panel(histories)
    n = len(dates)
    if n < 300:
        raise RuntimeError(f"Need >=300 common dates; got {n}")
    indexes = {s: {b["date"]: i for i, b in enumerate(histories[s])} for s in symbols}
    windows = [(n*k//3, n*(k+1)//3) for k in range(3)]
    prepared = []
    for wi, (start, end) in enumerate(windows, 1):
        rows, targets = strategy_rows(histories, start, end, dates, prices, symbols, indexes)
        if not rows:
            raise RuntimeError(f"Empty OOS window {wi}")
        prepared.append((wi, rows, targets))
    report = {
        "monte_carlo_runs": runs, "seed": seed,
        "turnover_matching_method": "random retention with closest feasible integer overlap",
        "universe_count": len(symbols),
        "calendar": {"start": dates[0], "end": dates[-1], "common_dates": n},
        "comparison_design": (
            "For each OOS day, random short portfolios match strategy short holding count and gross exposure. "
            "They retain a random subset of prior random holdings; feasible overlap is chosen to minimize "
            "the difference from strategy turnover. New names are sampled uniformly from the remaining "
            "universe. Equal negative weights, same close-to-close returns, costs and illustrative borrow "
            "rates. Each window starts flat; turnover matching is constrained by integer overlap."
        ),
        "aggregate_oos": {}, "windows": []
    }
    # Random paths are generated once per run/window and reused for all borrow rates.
    random_paths = []
    match_errors = []
    match_rates = []
    for wi, rows, strategy_targets in prepared:
        paths = []
        errors, rates = [], []
        for run in range(runs):
            rng = random.Random(seed + wi * 100000 + run)
            targets, err, match = matched_random_path(strategy_targets, symbols, rng)
            paths.append(targets); errors.append(err); rates.append(match)
        random_paths.append(paths)
        match_errors.append(errors); match_rates.append(rates)
    for wi_idx, (wi, rows, strategy_targets) in enumerate(prepared):
        window = {"window": wi, "start": rows[0][0], "end": rows[-1][1], "borrow_scenarios": {}}
        for rate in BORROW_RATES:
            strat_metrics, _, _, _ = path_metrics(rows, prices, strategy_targets, rate)
            random_metrics = [path_metrics(rows, prices, random_paths[wi_idx][run], rate)[0] for run in range(runs)]
            rret = [m["total_return"] for m in random_metrics]
            rsharpe = [m["sharpe"] for m in random_metrics]
            window["borrow_scenarios"][f"borrow_{int(rate*100)}pct"] = {
                "strategy": strat_metrics, "random_distribution": distribution(random_metrics),
                "random_at_least_as_good": {
                    "total_return_pct": round(100 * sum(x >= strat_metrics["total_return"] for x in rret) / runs, 2),
                    "sharpe_pct": round(100 * sum(x >= strat_metrics["sharpe"] for x in rsharpe) / runs, 2)
                },
                "turnover_matching": {
                    "mean_absolute_daily_turnover_error": round(sum(match_errors[wi_idx]) / runs, 6),
                    "share_days_within_0_02_turnover": round(100 * sum(match_rates[wi_idx]) / runs, 2)
                }
            }
        report["windows"].append(window)
    for rate in BORROW_RATES:
        key = f"borrow_{int(rate*100)}pct"
        strategy_returns, strategy_turnovers, strategy_holdings = [], [], []
        random_aggregate = []
        for run in range(runs):
            combined_returns, combined_turnovers, combined_holdings = [], [], []
            for wi_idx, (_, rows, strategy_targets) in enumerate(prepared):
                sm, sr, st, sh = path_metrics(rows, prices, strategy_targets, rate)
                if run == 0:
                    strategy_returns.extend(sr); strategy_turnovers.extend(st); strategy_holdings.extend(sh)
                _, rr, rt, rh = path_metrics(rows, prices, random_paths[wi_idx][run], rate)
                combined_returns.extend(rr); combined_turnovers.extend(rt); combined_holdings.extend(rh)
            random_aggregate.append(calc_metrics(combined_returns, combined_turnovers, combined_holdings))
        strat = calc_metrics(strategy_returns, strategy_turnovers, strategy_holdings)
        rr = [m["total_return"] for m in random_aggregate]
        rs = [m["sharpe"] for m in random_aggregate]
        report["aggregate_oos"][key] = {
            "strategy": strat, "random_distribution": distribution(random_aggregate),
            "random_at_least_as_good": {
                "total_return_pct": round(100 * sum(x >= strat["total_return"] for x in rr) / runs, 2),
                "sharpe_pct": round(100 * sum(x >= strat["sharpe"] for x in rs) / runs, 2)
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
            "Random portfolios use uniform entrants and random retention; turnover is matched to the closest feasible integer overlap, so a small residual mismatch can remain.",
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
