#!/usr/bin/env python3
"""M3.8 fair Monte Carlo controls for the M3.7 LONG strategy discovery grid."""
from __future__ import annotations
import json, math, random, sys
from datetime import date
from pathlib import Path
try:
    from m3_7_strategy_discovery import CANDIDATES, load_clean_histories, build_targets
    from m3_portfolio import common_panel, calc_metrics, COST_RATE
except ImportError:
    from scripts.m3_7_strategy_discovery import CANDIDATES, load_clean_histories, build_targets
    from scripts.m3_portfolio import common_panel, calc_metrics, COST_RATE

RUNS = 1000
SEED = 38001
MATCH_TOLERANCE = 0.02


def turnover_between(target, previous):
    return sum(abs(target.get(s, 0.0) - previous.get(s, 0.0))
               for s in target.keys() | previous.keys())


def matched_random_path(strategy_targets, symbols, rng):
    """Match daily holdings and gross exposure; minimize feasible turnover error."""
    universe = tuple(sorted(symbols))
    result, previous_random, previous_strategy = [], {}, {}
    errors, close_matches = [], 0
    for strategy_target in strategy_targets:
        count = len(strategy_target)
        exposure = sum(strategy_target.values())
        desired_turnover = turnover_between(strategy_target, previous_strategy)
        if count == 0 or exposure <= 0:
            chosen = {}
        else:
            weight = exposure / count
            previous_names = tuple(previous_random)
            previous_weight = (sum(previous_random.values()) / len(previous_names)
                               if previous_names else 0.0)
            min_overlap = max(0, len(previous_names) + count - len(universe))
            max_overlap = min(len(previous_names), count)
            feasible = []
            for overlap in range(min_overlap, max_overlap + 1):
                exits = len(previous_names) - overlap
                entries = count - overlap
                turnover = (overlap * abs(weight - previous_weight)
                            + exits * previous_weight + entries * weight)
                feasible.append((abs(turnover - desired_turnover), overlap))
            best_error = min(item[0] for item in feasible)
            best_overlaps = [overlap for error, overlap in feasible
                             if abs(error - best_error) < 1e-12]
            overlap = rng.choice(best_overlaps)
            retained = set(rng.sample(previous_names, overlap)) if overlap else set()
            available = [s for s in universe if s not in retained]
            entrants = rng.sample(available, count - overlap)
            chosen = {s: weight for s in retained | set(entrants)}
        actual = turnover_between(chosen, previous_random)
        errors.append(abs(actual - desired_turnover))
        close_matches += int(abs(actual - desired_turnover) <= MATCH_TOLERANCE)
        result.append(chosen)
        previous_random, previous_strategy = chosen, strategy_target
    mean_error = sum(errors) / len(errors) if errors else 0.0
    close_share = close_matches / len(errors) if errors else 0.0
    return result, mean_error, close_share


def percentile(values, p):
    xs = sorted(values)
    if not xs:
        return None
    pos = (len(xs) - 1) * p
    lo, hi = math.floor(pos), math.ceil(pos)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (pos - lo), 6)


def distribution(metrics):
    keys = ("total_return", "cagr", "max_drawdown", "sharpe",
            "average_daily_turnover", "average_holdings")
    return {key: {"p05": percentile([m[key] for m in metrics], .05),
                  "median": percentile([m[key] for m in metrics], .5),
                  "mean": round(sum(m[key] for m in metrics) / len(metrics), 6),
                  "p95": percentile([m[key] for m in metrics], .95)}
            for key in keys}


def evaluate_path(rows, prices, targets):
    returns, turnovers, holdings = [], [], []
    previous = {}
    for day, next_day in rows:
        target = targets[len(returns)]
        turnover = turnover_between(target, previous)
        gross = sum(w * (prices[s][next_day] / prices[s][day] - 1)
                    for s, w in target.items())
        returns.append(gross - turnover * COST_RATE)
        turnovers.append(turnover)
        holdings.append(len(target))
        previous = target
    return calc_metrics(returns, turnovers, holdings), returns, turnovers, holdings


def run_experiment(histories, runs=RUNS, seed=SEED):
    symbols = sorted(histories)
    dates, prices = common_panel(histories)
    n = len(dates)
    if n < 300:
        raise RuntimeError(f"Need >=300 common dates; got {n}")
    indexes = {s: {b["date"]: i for i, b in enumerate(histories[s])} for s in symbols}
    windows = [(n*k//3, n*(k+1)//3) for k in range(3)]
    report = {
        "monte_carlo_runs_per_candidate_window": runs, "seed": seed,
        "universe_count": len(symbols),
        "calendar": {"start": dates[0], "end": dates[-1], "common_dates": n},
        "comparison_design": (
            "For every M3.7 candidate and each of three chronological windows, generate 1,000 "
            "random long-only portfolios. Each random path matches the candidate's daily number "
            "of holdings and gross exposure exactly, uses equal positive weights, and selects "
            "names uniformly from the same clean universe. Random retention chooses the feasible "
            "integer overlap closest to the candidate's daily turnover. The same close-to-close "
            "returns and transaction-cost rate are applied. Each window starts flat."
        ),
        "turnover_matching": {}, "aggregate_oos": {}, "windows": []
    }
    prepared = {}
    for wi, (start, end) in enumerate(windows, 1):
        rows = [(dates[i], dates[i+1])
                for i in range(start, min(end, len(dates)-1))]
        if not rows:
            raise RuntimeError(f"Empty OOS window {wi}")
        targets_by_candidate = {
            name: [build_targets(histories, symbols, indexes, day, name) for day, _ in rows]
            for name in CANDIDATES
        }
        prepared[wi] = (rows, targets_by_candidate)
    for wi, (start, end) in enumerate(windows, 1):
        rows, targets_by_candidate = prepared[wi]
        window_result = {"window": wi, "start": rows[0][0], "end": rows[-1][1],
                         "candidates": {}}
        for ci, name in enumerate(CANDIDATES):
            strategy_targets = targets_by_candidate[name]
            strategy_metrics, strategy_returns, strategy_turnovers, strategy_holdings = evaluate_path(
                rows, prices, strategy_targets)
            random_metrics = []
            errors, close_shares = [], []
            for run in range(runs):
                rng = random.Random(seed + wi*1000000 + ci*10000 + run)
                random_targets, err, close_share = matched_random_path(strategy_targets, symbols, rng)
                metrics, _, _, _ = evaluate_path(rows, prices, random_targets)
                random_metrics.append(metrics)
                errors.append(err)
                close_shares.append(close_share)
            random_returns = [m["total_return"] for m in random_metrics]
            random_sharpes = [m["sharpe"] for m in random_metrics]
            window_result["candidates"][name] = {
                "strategy": strategy_metrics,
                "random_distribution": distribution(random_metrics),
                "random_at_least_as_good": {
                    "total_return_pct": round(100*sum(x >= strategy_metrics["total_return"] for x in random_returns)/runs, 2),
                    "sharpe_pct": round(100*sum(x >= strategy_metrics["sharpe"] for x in random_sharpes)/runs, 2)
                },
                "turnover_matching": {
                    "mean_absolute_daily_turnover_error": round(sum(errors)/runs, 6),
                    "mean_share_days_within_0_02": round(100*sum(close_shares)/runs, 2)
                }
            }
        report["windows"].append(window_result)
    for ci, name in enumerate(CANDIDATES):
        strategy_returns, strategy_turnovers, strategy_holdings = [], [], []
        random_aggregate = []
        for run in range(runs):
            combined_returns, combined_turnovers, combined_holdings = [], [], []
            for wi in (1, 2, 3):
                rows, targets_by_candidate = prepared[wi]
                strategy_targets = targets_by_candidate[name]
                sm, sr, st, sh = evaluate_path(rows, prices, strategy_targets)
                if run == 0:
                    strategy_returns.extend(sr); strategy_turnovers.extend(st); strategy_holdings.extend(sh)
                rng = random.Random(seed + wi*1000000 + ci*10000 + run)
                random_targets, _, _ = matched_random_path(strategy_targets, symbols, rng)
                _, rr, rt, rh = evaluate_path(rows, prices, random_targets)
                combined_returns.extend(rr); combined_turnovers.extend(rt); combined_holdings.extend(rh)
            random_aggregate.append(calc_metrics(combined_returns, combined_turnovers, combined_holdings))
        strategy = calc_metrics(strategy_returns, strategy_turnovers, strategy_holdings)
        random_returns = [m["total_return"] for m in random_aggregate]
        random_sharpes = [m["sharpe"] for m in random_aggregate]
        report["aggregate_oos"][name] = {
            "strategy": strategy,
            "random_distribution": distribution(random_aggregate),
            "random_at_least_as_good": {
                "total_return_pct": round(100*sum(x >= strategy["total_return"] for x in random_returns)/runs, 2),
                "sharpe_pct": round(100*sum(x >= strategy["sharpe"] for x in random_sharpes)/runs, 2)
            }
        }
    report["limitations"] = [
        "Random selection is a controlled diagnostic, not proof of future profitability.",
        "Turnover is matched to the closest feasible integer overlap; small residual errors remain.",
        "Random portfolios use equal weights, which may differ from the candidate's exact constituent weights.",
        "Only the existing quality-approved share sample is tested; it is not the full MOEX catalogue.",
        "Raw prices; corporate actions and dividends are not verified.",
        "No taxes, market impact, financing or cash yield are modeled.",
        "Testing nine candidates against many random paths creates selection bias; independent future validation is required."
    ]
    return report


def main():
    histories, _ = load_clean_histories()
    if len(histories) < 3:
        raise RuntimeError("Need at least 3 clean histories for M3.8")
    report = run_experiment(histories)
    report.update({"run_date": date.today().isoformat(),
                   "source": "public MOEX ISS daily candles",
                   "research_only": True, "read_only": True, "execution_enabled": False})
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m3_8_fair_random_benchmark.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("M3.8 AGGREGATE:", json.dumps({
        name: {"strategy_return": value["strategy"]["total_return"],
               "random_median_return": value["random_distribution"]["total_return"]["median"],
               "random_at_least_as_good_pct": value["random_at_least_as_good"]["total_return_pct"]}
        for name, value in report["aggregate_oos"].items()}, ensure_ascii=False))
    print("M3.8 RESULT: PASS — fair random benchmark completed")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"M3.8 FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
