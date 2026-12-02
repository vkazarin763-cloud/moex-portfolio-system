#!/usr/bin/env python3
"""M3.4.1 fair turnover-matched random controls for M3.3 adaptive portfolios."""
from __future__ import annotations
import json, math, random, sys
from datetime import date
from pathlib import Path

try:
    from m3_3_adaptive import market_state, exposure_for_breadth, load_clean_histories
    from m3_portfolio import common_panel, calc_metrics, target_weights, COST_RATE
except ImportError:
    from scripts.m3_3_adaptive import market_state, exposure_for_breadth, load_clean_histories
    from scripts.m3_portfolio import common_panel, calc_metrics, target_weights, COST_RATE

RUNS = 1000
SEED = 34101
MATCH_TOLERANCE = 0.02
MODES = {
    "baseline": "baseline",
    "breadth_55": "breadth_55",
    "breadth_plus_volatility": "breadth_volatility",
    "graduated_cash": "graduated_cash",
}


def build_targets(histories, symbols, indexes, day, mode):
    base = target_weights(symbols, histories, indexes, day)
    breadth, vol_by_symbol, median_vol = market_state(histories, indexes, symbols, day)
    target = dict(base)
    exposure = 1.0
    if mode == "breadth_55":
        exposure = 1.0 if breadth is not None and breadth >= 0.55 else 0.0
    elif mode == "breadth_volatility":
        if breadth is None or breadth < 0.55:
            target = {}
        else:
            target = {s: w for s, w in target.items()
                      if s in vol_by_symbol and median_vol is not None
                      and vol_by_symbol[s] <= median_vol}
    elif mode == "graduated_cash":
        exposure = exposure_for_breadth(breadth)
    elif mode != "baseline":
        raise ValueError(f"Unknown mode: {mode}")
    if mode in ("breadth_55", "graduated_cash"):
        target = {s: w * exposure for s, w in target.items()}
    return target


def turnover_between(target, previous):
    return sum(abs(target.get(s, 0.0) - previous.get(s, 0.0))
               for s in target.keys() | previous.keys())


def matched_random_path(strategy_targets, symbols, rng):
    """Match holdings and gross exposure exactly; minimize feasible turnover error."""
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
                exits, entries = len(previous_names) - overlap, count - overlap
                actual = (overlap * abs(weight - previous_weight)
                          + exits * previous_weight + entries * weight)
                feasible.append((abs(actual - desired_turnover), overlap))
            best_error = min(x[0] for x in feasible)
            overlaps = [n for error, n in feasible if abs(error-best_error) < 1e-12]
            overlap = rng.choice(overlaps)
            retained = set(rng.sample(previous_names, overlap)) if overlap else set()
            available = [s for s in universe if s not in set(previous_names)]
            entrants = rng.sample(available, count-overlap)
            chosen = {s: weight for s in retained | set(entrants)}
        actual_turnover = turnover_between(chosen, previous_random)
        errors.append(abs(actual_turnover - desired_turnover))
        close_matches += int(abs(actual_turnover - desired_turnover) <= MATCH_TOLERANCE)
        result.append(chosen)
        previous_random, previous_strategy = chosen, strategy_target
    return (result,
            sum(errors)/len(errors) if errors else 0.0,
            100*close_matches/len(errors) if errors else 0.0)


def percentile(values, p):
    xs = sorted(values)
    if not xs:
        return None
    pos = (len(xs)-1)*p
    lo, hi = math.floor(pos), math.ceil(pos)
    return round(xs[lo] + (xs[hi]-xs[lo])*(pos-lo), 6)


def distribution(metrics):
    keys = ("total_return", "cagr", "max_drawdown", "sharpe",
            "average_daily_turnover", "average_holdings")
    return {key: {"p05": percentile([m[key] for m in metrics], .05),
                  "median": percentile([m[key] for m in metrics], .5),
                  "mean": round(sum(m[key] for m in metrics)/len(metrics), 6),
                  "p95": percentile([m[key] for m in metrics], .95)}
            for key in keys}


def evaluate_path(rows, prices, targets):
    returns, turnovers, holdings = [], [], []
    previous = {}
    for j, (day, next_day) in enumerate(rows):
        target = targets[j]
        traded = turnover_between(target, previous)
        gross = sum(w*(prices[s][next_day]/prices[s][day]-1)
                    for s, w in target.items())
        returns.append(gross-traded*COST_RATE)
        turnovers.append(traded)
        holdings.append(len(target))
        previous = target
    return calc_metrics(returns, turnovers, holdings), returns, turnovers, holdings


def run_experiment(histories, runs=RUNS, seed=SEED):
    symbols = sorted(histories)
    dates, prices = common_panel(histories)
    if len(dates) < 300:
        raise RuntimeError(f"Need >=300 common dates; got {len(dates)}")
    indexes = {s: {b["date"]: i for i, b in enumerate(histories[s])} for s in symbols}
    windows = [(len(dates)*k//3, len(dates)*(k+1)//3) for k in range(3)]
    prepared = {}
    for wi, (start, end) in enumerate(windows, 1):
        rows = [(dates[i], dates[i+1]) for i in range(start, min(end, len(dates)-1))]
        prepared[wi] = {
            "rows": rows,
            "targets": {name: [build_targets(histories, symbols, indexes, day, mode)
                               for day, _ in rows]
                        for name, mode in MODES.items()}
        }
    report = {
        "run_date": date.today().isoformat(),
        "experiment": "M3.4.1 adaptive fair random benchmark",
        "research_only": True, "read_only": True, "execution_enabled": False,
        "monte_carlo_runs_per_variant_window": runs, "seed": seed,
        "universe_count": len(symbols),
        "calendar": {"start": dates[0], "end": dates[-1], "common_dates": len(dates)},
        "comparison_design": (
            "For each M3.3 adaptive variant and each of three chronological OOS windows, "
            "generate random long-only paths matching daily holdings count and gross exposure "
            "exactly. Random names are sampled uniformly; random retention selects the feasible "
            "integer overlap closest to the strategy's turnover. Identical close-to-close returns "
            "and transaction costs are applied. Each window starts flat."
        ),
        "turnover_matching": "Closest feasible integer overlap; residual turnover error is reported.",
        "aggregate_oos": {}, "windows": [],
        "limitations": [
            "Random controls are diagnostic, not proof of future profitability.",
            "Turnover matching is closest-feasible; small residual errors remain.",
            "Random portfolios use equal weights while matching gross exposure and holding count.",
            "Only the existing quality-approved share sample is tested.",
            "Raw prices; corporate actions and dividends are not verified.",
            "No taxes, market impact, financing or cash yield are modeled."
        ]
    }
    for wi in (1, 2, 3):
        rows = prepared[wi]["rows"]
        item = {"window": wi, "start": rows[0][0], "end": rows[-1][1], "variants": {}}
        for ci, name in enumerate(MODES):
            strategy_targets = prepared[wi]["targets"][name]
            sm, _, _, _ = evaluate_path(rows, prices, strategy_targets)
            random_metrics, errors, close_shares = [], [], []
            for run in range(runs):
                rng = random.Random(seed + wi*1000000 + ci*10000 + run)
                random_targets, err, close_share = matched_random_path(strategy_targets, symbols, rng)
                rm, _, _, _ = evaluate_path(rows, prices, random_targets)
                random_metrics.append(rm)
                errors.append(err)
                close_shares.append(close_share)
            random_returns = [m["total_return"] for m in random_metrics]
            random_sharpes = [m["sharpe"] for m in random_metrics]
            item["variants"][name] = {
                "strategy": sm,
                "random_distribution": distribution(random_metrics),
                "random_at_least_as_good": {
                    "total_return_pct": round(100*sum(x >= sm["total_return"] for x in random_returns)/runs, 2),
                    "sharpe_pct": round(100*sum(x >= sm["sharpe"] for x in random_sharpes)/runs, 2)
                },
                "turnover_matching": {
                    "mean_absolute_daily_turnover_error": round(sum(errors)/runs, 6),
                    "mean_share_days_within_0_02": round(sum(close_shares)/runs, 2)
                }
            }
        report["windows"].append(item)
    for ci, name in enumerate(MODES):
        strategy_returns, strategy_turnovers, strategy_holdings = [], [], []
        random_aggregate = []
        for run in range(runs):
            combined_returns, combined_turnovers, combined_holdings = [], [], []
            for wi in (1, 2, 3):
                rows = prepared[wi]["rows"]
                strategy_targets = prepared[wi]["targets"][name]
                sm, sr, st, sh = evaluate_path(rows, prices, strategy_targets)
                if run == 0:
                    strategy_returns.extend(sr)
                    strategy_turnovers.extend(st)
                    strategy_holdings.extend(sh)
                rng = random.Random(seed + wi*1000000 + ci*10000 + run)
                random_targets, _, _ = matched_random_path(strategy_targets, symbols, rng)
                _, rr, rt, rh = evaluate_path(rows, prices, random_targets)
                combined_returns.extend(rr)
                combined_turnovers.extend(rt)
                combined_holdings.extend(rh)
            random_aggregate.append(calc_metrics(combined_returns, combined_turnovers, combined_holdings))
        strategy = calc_metrics(strategy_returns, strategy_turnovers, strategy_holdings)
        rr = [m["total_return"] for m in random_aggregate]
        rs = [m["sharpe"] for m in random_aggregate]
        report["aggregate_oos"][name] = {
            "strategy": strategy,
            "random_distribution": distribution(random_aggregate),
            "random_at_least_as_good": {
                "total_return_pct": round(100*sum(x >= strategy["total_return"] for x in rr)/runs, 2),
                "sharpe_pct": round(100*sum(x >= strategy["sharpe"] for x in rs)/runs, 2)
            }
        }
    return report


def main():
    histories, quality = load_clean_histories()
    if len(histories) < 3:
        raise RuntimeError("Need at least 3 clean histories")
    report = run_experiment(histories)
    report["source"] = "public MOEX ISS daily candles"
    report["quality_audit"] = {s: {"status": q["status"], "event_count": q["event_count"]}
                               for s, q in quality.items()}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m3_4_1_adaptive_fair_benchmark.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("M3.4.1 AGGREGATE:", json.dumps({
        name: {"strategy_return": value["strategy"]["total_return"],
               "random_median_return": value["random_distribution"]["total_return"]["median"],
               "random_at_least_as_good_pct": value["random_at_least_as_good"]["total_return_pct"]}
        for name, value in report["aggregate_oos"].items()}, ensure_ascii=False))
    print("M3.4.1 RESULT: PASS")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"M3.4.1 FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
