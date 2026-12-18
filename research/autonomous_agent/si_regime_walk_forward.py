"""Regime-conditioned, strictly chronological walk-forward selector for Si. Research only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from research.autonomous_agent.exit_management_backtest import (
    CANDIDATES, _simulate, _trend_signal, TICK_SCENARIOS,
)
from research.autonomous_agent.exit_management_data import build_readiness_report
from research.autonomous_agent.regime_selector import REGIME_RULES, classify_market_regimes
from research.autonomous_agent.strategy_batch import build_hypothesis_signals
from research.carver_moex.roll_audit import audit_roll_calendar
from research.carver_moex.strategy_backtest_quarterly import SI_TICK_VALUE_RUB, build_causal_series

TRAIN_SESSIONS = 252
TEST_SESSIONS = 63
TICKS_FOR_SELECTION = 2.0
MIN_REGIME_SESSIONS = 40
MIN_TRAIN_TRADES = 5
DRAWDOWN_BUDGET_RUB = 12_500.0
ATR_EXITS = (("hold_until_opposite_signal", None), ("trend_reversal", None),
             ("atr_trailing_stop", 2.0), ("atr_trailing_stop", 3.0))
FIXED_BASELINE = ("vol_scaled_mom_20", "atr_trailing_stop", 2.0)


def _candidate_id(strategy: str, method: str, multiplier: float | None) -> str:
    exit_name = method if multiplier is None else f"atr_trailing_{multiplier:g}x"
    return f"{strategy}__{exit_name}"


def select_for_regime(training_rows: list[dict], current_regime: str) -> dict:
    """Choose only from training-period evidence; otherwise explicitly stay flat."""
    eligible = []
    for item in training_rows:
        bucket = item["by_regime"].get(current_regime)
        stats = item["training"]
        if not bucket or bucket["sessions"] < MIN_REGIME_SESSIONS:
            continue
        if stats["trade_count"] < MIN_TRAIN_TRADES:
            continue
        if stats["max_drawdown_rub_per_contract"] > DRAWDOWN_BUDGET_RUB:
            continue
        if stats["net_pnl_after_removing_largest_winning_trade_rub"] <= 0:
            continue
        if bucket["net_pnl_rub_per_contract"] <= 0:
            continue
        eligible.append({
            **item,
            "selection_score_mean_regime_session_pnl": (
                bucket["net_pnl_rub_per_contract"] / bucket["sessions"]
            ),
        })
    if not eligible:
        return {"decision": "no_selection", "reason": "no candidate passed all frozen training gates"}
    eligible.sort(key=lambda x: (
        x["selection_score_mean_regime_session_pnl"],
        x["training"]["annualized_daily_sharpe"],
        -x["training"]["max_drawdown_rub_per_contract"],
    ), reverse=True)
    best = eligible[0]
    return {
        "decision": "selected",
        "candidate_id": best["candidate_id"],
        "strategy": best["strategy"],
        "exit": best["exit"],
        "selection_score_mean_regime_session_pnl": round(
            best["selection_score_mean_regime_session_pnl"], 4
        ),
        "eligible_candidates": len(eligible),
        "reason": "highest mean net P/L per matching-regime training session after all gates",
    }


def _bucket_daily(daily: list[float], labels: list[str]) -> dict:
    buckets: dict[str, list[float]] = {}
    for label, pnl in zip(labels, daily):
        buckets.setdefault(label, []).append(float(pnl))
    return {
        name: {
            "sessions": len(values),
            "net_pnl_rub_per_contract": round(sum(values), 2),
            "mean_pnl_per_session_rub": round(sum(values) / len(values), 4),
        }
        for name, values in buckets.items()
    }


def _run_one(rows, bars, atr, signal, trend, start, end, ticks, method, multiplier):
    # end is exclusive in P/L intervals; include the close at rows[end] for liquidation.
    sliced_rows, sliced_bars, sliced_atr = rows[:end + 1], bars[:end + 1], atr[:end + 1]
    result = _simulate(
        sliced_rows, sliced_bars, sliced_atr, signal, trend, start,
        float(ticks), method, multiplier, SI_TICK_VALUE_RUB,
    )
    daily = result.pop("daily_pnl_rub_per_contract")
    result.pop("trade_log")
    return result, daily


def run_walk_forward(payload: dict) -> dict:
    audit = audit_roll_calendar(payload, expiry_buffer_days=7)
    series = build_causal_series(payload, audit)
    readiness = build_readiness_report(payload)
    if readiness["status"] != "ready_for_exit_backtest":
        raise ValueError("causal OHLC/ATR readiness audit failed")
    rows, bars, atr = series["rows"], readiness["bars"], readiness["atr_14"]
    if not (len(rows) == len(bars) == len(atr)):
        raise ValueError("OHLC, ATR and close series are misaligned")
    if len(rows) <= TRAIN_SESSIONS + 1:
        raise ValueError("not enough history for a 252-session training window and test")

    regimes = classify_market_regimes(rows)
    regime_labels = [r["composite_regime"] for r in regimes]
    signals = build_hypothesis_signals(rows)
    trend = _trend_signal(rows)

    candidate_specs = [
        (strategy, method, multiplier)
        for strategy in CANDIDATES
        for method, multiplier in ATR_EXITS
    ]
    folds = []
    adaptive_daily_all, baseline_daily_all = [], []
    cursor = TRAIN_SESSIONS
    while cursor < len(rows) - 1:
        train_start = cursor - TRAIN_SESSIONS
        test_end = min(cursor + TEST_SESSIONS, len(rows) - 1)
        # Regime is known at the preceding close, before the first test interval begins.
        active_regime = regime_labels[cursor - 1]
        training_rows = []

        for strategy, method, multiplier in candidate_specs:
            train_stats, train_daily = _run_one(
                rows, bars, atr, signals[strategy], trend,
                train_start, cursor, TICKS_FOR_SELECTION, method, multiplier,
            )
            labels = regime_labels[train_start:cursor]
            training_rows.append({
                "candidate_id": _candidate_id(strategy, method, multiplier),
                "strategy": strategy,
                "exit": method if multiplier is None else f"atr_trailing_{multiplier:g}x",
                "training": {
                    "net_pnl_rub_per_contract": train_stats["net_pnl_rub_per_contract"],
                    "max_drawdown_rub_per_contract": train_stats["max_drawdown_rub_per_contract"],
                    "annualized_daily_sharpe": train_stats["annualized_daily_sharpe"],
                    "trade_count": train_stats["trade_count"],
                    "net_pnl_after_removing_largest_winning_trade_rub":
                        train_stats["net_pnl_after_removing_largest_winning_trade_rub"],
                },
                "by_regime": _bucket_daily(train_daily, labels),
            })

        decision = select_for_regime(training_rows, active_regime)
        fold = {
            "train_from": rows[train_start]["date"],
            "train_to": rows[cursor - 1]["date"],
            "test_from": rows[cursor]["date"],
            "test_to": rows[test_end - 1]["date"],
            "training_sessions": TRAIN_SESSIONS,
            "test_sessions": test_end - cursor,
            "regime_known_at_previous_close": active_regime,
            "selection": decision,
            "cost_sensitivity": {},
        }

        for ticks in TICK_SCENARIOS:
            baseline_stats, baseline_daily = _run_one(
                rows, bars, atr, signals[FIXED_BASELINE[0]], trend,
                cursor, test_end, ticks, FIXED_BASELINE[1], FIXED_BASELINE[2],
            )
            if decision["decision"] == "selected":
                chosen = next(x for x in candidate_specs
                              if _candidate_id(*x) == decision["candidate_id"])
                chosen_strategy, chosen_method, chosen_multiplier = chosen
                adaptive_stats, adaptive_daily = _run_one(
                    rows, bars, atr, signals[chosen_strategy], trend,
                    cursor, test_end, ticks, chosen_method, chosen_multiplier,
                )
                selected_id = decision["candidate_id"]
            else:
                adaptive_stats = {
                    "net_pnl_rub_per_contract": 0.0,
                    "max_drawdown_rub_per_contract": 0.0,
                    "annualized_daily_sharpe": 0.0,
                    "trade_count": 0,
                    "net_pnl_after_removing_largest_winning_trade_rub": 0.0,
                    "estimated_commission_rub_per_contract": 0.0,
                    "estimated_tick_cost_rub_per_contract": 0.0,
                }
                adaptive_daily = [0.0] * (test_end - cursor)
                selected_id = None
            fold["cost_sensitivity"][str(int(ticks))] = {
                "adaptive": {k: adaptive_stats.get(k) for k in (
                    "net_pnl_rub_per_contract", "max_drawdown_rub_per_contract",
                    "annualized_daily_sharpe", "trade_count",
                    "net_pnl_after_removing_largest_winning_trade_rub",
                    "estimated_commission_rub_per_contract",
                    "estimated_tick_cost_rub_per_contract")},
                "fixed_vol_scaled_mom_20_atr_2x": {k: baseline_stats.get(k) for k in (
                    "net_pnl_rub_per_contract", "max_drawdown_rub_per_contract",
                    "annualized_daily_sharpe", "trade_count",
                    "net_pnl_after_removing_largest_winning_trade_rub",
                    "estimated_commission_rub_per_contract",
                    "estimated_tick_cost_rub_per_contract")},
                "adaptive_selected_candidate": selected_id,
            }
            if ticks == TICKS_FOR_SELECTION:
                adaptive_daily_all.extend(adaptive_daily)
                baseline_daily_all.extend(baseline_daily)
        folds.append(fold)
        cursor = test_end

    def aggregate(values):
        total = round(sum(values), 2)
        equity, peak, dd = 0.0, 0.0, 0.0
        for value in values:
            equity += value
            peak = max(peak, equity)
            dd = max(dd, peak - equity)
        return {
            "sessions": len(values),
            "net_pnl_rub_per_contract": total,
            "net_pnl_pct_of_50000_reference_not_account_return": round(total / 50000 * 100, 2),
            "max_drawdown_rub_per_contract": round(dd, 2),
        }

    return {
        "schema_version": 1,
        "status": "research_only_regime_conditioned_walk_forward",
        "instrument": "Si quarterly futures",
        "bars": len(rows),
        "walk_forward": {
            "training_sessions": TRAIN_SESSIONS,
            "test_sessions": TEST_SESSIONS,
            "test_blocks": len(folds),
            "selection_cost_ticks_per_side": TICKS_FOR_SELECTION,
            "candidate_count": len(candidate_specs),
            "candidate_pool": [_candidate_id(*x) for x in candidate_specs],
            "fixed_baseline": "vol_scaled_mom_20 + ATR trailing 2x",
            "selection_rules": {
                "regime_observation_minimum": MIN_REGIME_SESSIONS,
                "minimum_training_trades": MIN_TRAIN_TRADES,
                "max_training_drawdown_rub_per_contract": DRAWDOWN_BUDGET_RUB,
                "requires_positive_matching_regime_net_pnl": True,
                "requires_positive_training_pnl_after_removing_largest_winner": True,
                "fallback": "no_selection; remain flat for the entire next test block",
                "ranking": "mean net P/L per matching-regime training session; Sharpe then lower drawdown as tie-breakers",
            },
            "test_selection_uses_test_data": False,
            "test_blocks_are_non_overlapping": True,
        },
        "aggregate_test_results_at_2_ticks_per_side": {
            "adaptive_regime_selector": aggregate(adaptive_daily_all),
            "fixed_vol_scaled_mom_20_atr_2x": aggregate(baseline_daily_all),
        },
        "folds": folds,
        "regime_rules": REGIME_RULES,
        "limitations": [
            "The historical candidate family was previously inspected, so this is not a pristine independent holdout.",
            "Only two-tick training selection is used; 1/2/4 tick test sensitivity does not change the selected candidate.",
            "The regime is sampled at the prior close and one candidate is held for each 63-session block; no intra-block switching.",
            "The selector's flat fallback is simulated as zero exposure and is not a brokerage account simulation.",
            "OHLC stop path, actual spread, market impact, queue priority, historical margin, exchange fees and taxes are unavailable.",
            "P/L is per contract; percent of 50,000 RUB is a scale reference, not account return. Margin affordability is unknown.",
            "Continuous adjusted closes and roll execution remain approximations; historical contract specifications require effective-date verification.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", default="si-regime-walk-forward.json")
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = run_walk_forward(payload)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "test_blocks": len(report["folds"]),
                      "aggregate": report["aggregate_test_results_at_2_ticks_per_side"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
