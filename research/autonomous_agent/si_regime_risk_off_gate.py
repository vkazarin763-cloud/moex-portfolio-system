"""Single-strategy, regime-conditioned risk-off gate. Research only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from research.autonomous_agent.exit_management_backtest import (
    CAPITAL, TICK_SCENARIOS, _simulate, _trend_signal,
)
from research.autonomous_agent.exit_management_data import build_readiness_report
from research.autonomous_agent.regime_selector import REGIME_RULES, classify_market_regimes
from research.autonomous_agent.strategy_batch import build_hypothesis_signals
from research.carver_moex.roll_audit import audit_roll_calendar
from research.carver_moex.strategy_backtest_quarterly import SI_TICK_VALUE_RUB, build_causal_series

TRAIN_SESSIONS = 252
TEST_SESSIONS = 63
SELECTION_TICKS = 2.0
MIN_REGIME_SESSIONS = 40
MIN_TRAIN_TRADES = 5
MAX_TRAIN_DRAWDOWN_RUB = 12_500.0
FIXED_STRATEGY = "vol_scaled_mom_20"
FIXED_EXIT = "atr_trailing_stop"
FIXED_ATR_MULTIPLIER = 2.0


def regime_gate(training_stats: dict, daily_pnl: list[float], labels: list[str]) -> dict:
    """Allow a regime only with enough observations and positive robust training P/L.

    Robustness removes the largest positive daily contribution within each regime.
    This is deliberately labelled a session-level proxy, not a trade-level statistic.
    """
    if len(daily_pnl) != len(labels):
        raise ValueError("daily P/L and regime labels must align")
    buckets: dict[str, list[float]] = {}
    for label, pnl in zip(labels, daily_pnl):
        buckets.setdefault(label, []).append(float(pnl))
    decisions = {}
    for regime, values in sorted(buckets.items()):
        total = sum(values)
        largest_positive_session = max((x for x in values if x > 0), default=0.0)
        robust = total - largest_positive_session
        reasons = []
        if len(values) < MIN_REGIME_SESSIONS:
            reasons.append("insufficient_regime_sessions")
        if training_stats["trade_count"] < MIN_TRAIN_TRADES:
            reasons.append("insufficient_total_training_trades")
        if training_stats["max_drawdown_rub_per_contract"] > MAX_TRAIN_DRAWDOWN_RUB:
            reasons.append("training_drawdown_over_budget")
        if total <= 0:
            reasons.append("non_positive_regime_training_pnl")
        if robust <= 0:
            reasons.append("regime_profit_depends_on_largest_positive_session")
        decisions[regime] = {
            "decision": "allow" if not reasons else "block",
            "sessions": len(values),
            "training_net_pnl_rub_per_contract": round(total, 2),
            "after_removing_largest_positive_session_rub": round(robust, 2),
            "largest_positive_session_is_robustness_proxy": True,
            "reasons": reasons,
        }
    return decisions


def _run(rows, bars, atr, signal, trend, start, end, ticks):
    result = _simulate(
        rows[:end + 1], bars[:end + 1], atr[:end + 1], signal, trend,
        start, float(ticks), FIXED_EXIT, FIXED_ATR_MULTIPLIER, SI_TICK_VALUE_RUB,
    )
    daily = result.pop("daily_pnl_rub_per_contract")
    result.pop("trade_log")
    return result, daily


def run_risk_off_gate(payload: dict) -> dict:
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

    labels = [r["composite_regime"] for r in classify_market_regimes(rows)]
    signal = build_hypothesis_signals(rows)[FIXED_STRATEGY]
    trend = _trend_signal(rows)
    folds = []
    gated_all, always_all = [], []
    cursor = TRAIN_SESSIONS
    while cursor < len(rows) - 1:
        train_start = cursor - TRAIN_SESSIONS
        test_end = min(cursor + TEST_SESSIONS, len(rows) - 1)
        train_stats, train_daily = _run(
            rows, bars, atr, signal, trend, train_start, cursor, SELECTION_TICKS
        )
        gate = regime_gate(train_stats, train_daily, labels[train_start:cursor])
        active_regime = labels[cursor - 1]  # known at the preceding close
        regime_decision = gate.get(active_regime, {
            "decision": "block", "reasons": ["regime_not_observed_in_training"],
            "sessions": 0, "training_net_pnl_rub_per_contract": 0.0,
            "after_removing_largest_positive_session_rub": 0.0,
            "largest_positive_session_is_robustness_proxy": True,
        })
        fold = {
            "train_from": rows[train_start]["date"],
            "train_to": rows[cursor - 1]["date"],
            "test_from": rows[cursor]["date"],
            "test_to": rows[test_end - 1]["date"],
            "regime_known_at_previous_close": active_regime,
            "regime_gate": regime_decision,
            "allowed_regimes_from_training": sorted(
                k for k, v in gate.items() if v["decision"] == "allow"
            ),
            "cost_sensitivity": {},
        }
        for ticks in TICK_SCENARIOS:
            baseline, baseline_daily = _run(rows, bars, atr, signal, trend, cursor, test_end, ticks)
            if regime_decision["decision"] == "allow":
                gated, gated_daily = _run(rows, bars, atr, signal, trend, cursor, test_end, ticks)
            else:
                gated = {
                    "net_pnl_rub_per_contract": 0.0, "max_drawdown_rub_per_contract": 0.0,
                    "annualized_daily_sharpe": 0.0, "trade_count": 0,
                    "net_pnl_after_removing_largest_winning_trade_rub": 0.0,
                    "estimated_commission_rub_per_contract": 0.0,
                    "estimated_tick_cost_rub_per_contract": 0.0,
                }
                gated_daily = [0.0] * (test_end - cursor)
            keys = ("net_pnl_rub_per_contract", "max_drawdown_rub_per_contract",
                    "annualized_daily_sharpe", "trade_count",
                    "net_pnl_after_removing_largest_winning_trade_rub",
                    "estimated_commission_rub_per_contract", "estimated_tick_cost_rub_per_contract")
            fold["cost_sensitivity"][str(int(ticks))] = {
                "risk_off_gate": {k: gated.get(k) for k in keys},
                "always_on_fixed_strategy": {k: baseline.get(k) for k in keys},
            }
            if ticks == SELECTION_TICKS:
                gated_all.extend(gated_daily)
                always_all.extend(baseline_daily)
        folds.append(fold)
        cursor = test_end

    def aggregate(values):
        total, equity, peak, dd = sum(values), 0.0, 0.0, 0.0
        for value in values:
            equity += value
            peak = max(peak, equity)
            dd = max(dd, peak - equity)
        return {
            "sessions": len(values),
            "net_pnl_rub_per_contract": round(total, 2),
            "net_pnl_pct_of_50000_reference_not_account_return": round(total / CAPITAL * 100, 2),
            "max_drawdown_rub_per_contract": round(dd, 2),
        }

    return {
        "schema_version": 1,
        "status": "research_only_single_strategy_regime_risk_off_gate",
        "instrument": "Si quarterly futures",
        "fixed_strategy": f"{FIXED_STRATEGY} + ATR trailing 2x",
        "bars": len(rows),
        "walk_forward": {
            "training_sessions": TRAIN_SESSIONS, "test_sessions": TEST_SESSIONS,
            "test_blocks": len(folds), "selection_cost_ticks_per_side": SELECTION_TICKS,
            "minimum_regime_sessions": MIN_REGIME_SESSIONS,
            "minimum_total_training_trades": MIN_TRAIN_TRADES,
            "maximum_training_drawdown_rub_per_contract": MAX_TRAIN_DRAWDOWN_RUB,
            "regime_requires_positive_training_pnl": True,
            "robustness_gate": "regime training net P/L remains positive after removing largest positive session; session-level proxy, not trade-level",
            "test_selection_uses_test_data": False, "test_blocks_are_non_overlapping": True,
            "blocked_regime_fallback": "flat for the complete 63-session test block",
        },
        "aggregate_test_results_at_2_ticks_per_side": {
            "regime_risk_off_gate": aggregate(gated_all),
            "always_on_same_fixed_strategy": aggregate(always_all),
            "all_flat": aggregate([0.0] * len(gated_all)),
        },
        "folds": folds,
        "regime_rules": REGIME_RULES,
        "limitations": [
            "The regime gate is sampled at the prior close and held for each 63-session test block.",
            "Largest-positive-session removal is only a robustness proxy; it is not largest-trade removal.",
            "The gate uses one fixed strategy and does not switch strategies or optimize parameters.",
            "Flat fallback is zero simulated exposure, not a brokerage account simulation.",
            "OHLC stop path, actual spread, market impact, queue priority, historical margin, exchange fees and taxes are unavailable.",
            "P/L is per contract; percent of 50,000 RUB is a scale reference, not account return. Margin affordability is unknown.",
            "Continuous adjusted closes and roll execution remain approximations; historical contract specifications require effective-date verification.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", default="si-regime-risk-off-gate.json")
    args = parser.parse_args()
    report = run_risk_off_gate(json.loads(Path(args.input).read_text(encoding="utf-8")))
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "test_blocks": len(report["folds"]),
                      "aggregate": report["aggregate_test_results_at_2_ticks_per_side"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
