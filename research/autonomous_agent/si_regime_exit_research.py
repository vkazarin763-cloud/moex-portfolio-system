"""Causal Si regime attribution for the frozen OHLC exit experiment. Research only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from research.autonomous_agent.exit_management_backtest import (
    CANDIDATES, TICK_SCENARIOS, _simulate, _trend_signal,
)
from research.autonomous_agent.exit_management_data import build_readiness_report
from research.autonomous_agent.regime_selector import REGIME_RULES, classify_market_regimes
from research.autonomous_agent.strategy_batch import build_hypothesis_signals
from research.carver_moex.roll_audit import audit_roll_calendar
from research.carver_moex.strategy_backtest_quarterly import SI_TICK_VALUE_RUB, build_causal_series

ATR_EXITS = (("hold_until_opposite_signal", None), ("trend_reversal", None),
             ("atr_trailing_stop", 2.0), ("atr_trailing_stop", 3.0))
TRAIN_SESSIONS = 252
TEST_SESSIONS = 63


def _summary(values: list[float]) -> dict:
    if not values:
        return {"sessions": 0, "net_pnl_rub_per_contract": 0.0, "positive_session_pct": None}
    return {
        "sessions": len(values),
        "net_pnl_rub_per_contract": round(sum(values), 2),
        "mean_pnl_per_session_rub": round(sum(values) / len(values), 2),
        "positive_session_pct": round(sum(v > 0 for v in values) / len(values) * 100, 2),
    }


def run_regime_research(payload: dict) -> dict:
    audit = audit_roll_calendar(payload, expiry_buffer_days=7)
    series = build_causal_series(payload, audit)
    readiness = build_readiness_report(payload)
    if readiness["status"] != "ready_for_exit_backtest":
        raise ValueError("causal OHLC/ATR readiness audit failed")
    rows, bars, atr = series["rows"], readiness["bars"], readiness["atr_14"]
    if not (len(rows) == len(bars) == len(atr)):
        raise ValueError("OHLC, ATR and close series are misaligned")
    regimes = classify_market_regimes(rows)
    signals = build_hypothesis_signals(rows)
    trend = _trend_signal(rows)
    oos_start = max(61, int(len(rows) * 0.60)) - 1
    regime_names = sorted({r["composite_regime"] for r in regimes[oos_start:-1]})
    results = []

    for strategy in CANDIDATES:
        for method, multiplier in ATR_EXITS:
            for ticks in TICK_SCENARIOS:
                sim = _simulate(rows, bars, atr, signals[strategy], trend, oos_start,
                                float(ticks), method, multiplier, SI_TICK_VALUE_RUB)
                daily = sim.pop("daily_pnl_rub_per_contract")
                trades = sim.pop("trade_log")
                labels = [regimes[i]["composite_regime"] for i in range(oos_start, len(rows)-1)]
                if len(daily) != len(labels):
                    raise ValueError("daily P/L and regime labels are misaligned")
                buckets = {}
                for label, pnl in zip(labels, daily):
                    buckets.setdefault(label, []).append(float(pnl))
                by_regime = {name: _summary(buckets.get(name, [])) for name in regime_names}
                # Chronological 63-session test blocks. Candidate definitions and exit rules remain frozen.
                folds = []
                first_test = oos_start + TRAIN_SESSIONS
                cursor = first_test
                while cursor < len(rows)-1:
                    end = min(cursor + TEST_SESSIONS, len(rows)-1)
                    offset_a, offset_b = cursor-oos_start, end-oos_start
                    test_values = daily[offset_a:offset_b]
                    test_labels = labels[offset_a:offset_b]
                    fold_buckets = {}
                    for label, pnl in zip(test_labels, test_values):
                        fold_buckets.setdefault(label, []).append(float(pnl))
                    folds.append({
                        "train_history_sessions_available": TRAIN_SESSIONS,
                        "test_from": rows[cursor]["date"], "test_to": rows[end-1]["date"],
                        "test": _summary(test_values),
                        "by_regime": {name: _summary(fold_buckets.get(name, []))
                                      for name in sorted(fold_buckets)},
                    })
                    cursor = end
                results.append({
                    "strategy": strategy,
                    "exit": method if multiplier is None else f"atr_trailing_{multiplier:g}x",
                    "ticks_per_side": float(ticks),
                    "overall_oos": {k: v for k, v in sim.items()
                                    if k in ("net_pnl_rub_per_contract", "max_drawdown_rub_per_contract",
                                             "annualized_daily_sharpe", "trade_count",
                                             "largest_gross_trade_pct_of_gross_winning_trades",
                                             "net_pnl_after_removing_largest_winning_trade_rub",
                                             "estimated_commission_rub_per_contract",
                                             "estimated_tick_cost_rub_per_contract")},
                    "by_regime": by_regime,
                    "chronological_test_blocks": folds,
                    "trade_count": len(trades),
                })

    return {
        "schema_version": 1,
        "status": "research_only_causal_regime_attribution",
        "instrument": "Si quarterly futures",
        "period": {"from": rows[oos_start]["date"], "to": rows[-1]["date"]},
        "bars": len(rows),
        "oos_sessions": len(rows)-1-oos_start,
        "regime_rules": REGIME_RULES,
        "frozen_strategies": list(CANDIDATES),
        "frozen_exit_rules": ["hold_until_opposite_signal", "trend_reversal", "ATR trailing 2x", "ATR trailing 3x"],
        "cost_scenarios_ticks_per_side": list(TICK_SCENARIOS),
        "walk_forward_reporting": {
            "prior_history_context_sessions": TRAIN_SESSIONS,
            "test_block_sessions": TEST_SESSIONS,
            "selection_or_parameter_tuning": "none; all strategies, exit rules and regime thresholds frozen before this report",
            "interpretation": "Chronological stability slices, not independent samples and not an adaptive selector.",
        },
        "regime_timeline": regimes[oos_start:],
        "results": results,
        "limitations": [
            "Regime attribution is descriptive: a trade may have entered in one regime and earned P/L in another.",
            "No adaptive regime-to-strategy switching is tested; regime buckets are not independent validation.",
            "Daily OHLC stop path, actual spread, market impact and queue priority are unavailable.",
            "Historical margin, exchange fees, taxes and futures carry are excluded.",
            "P/L is per contract; division by 50,000 RUB is not an account return and margin affordability is unknown.",
            "Historical tick specifications and contract-level roll execution require separate effective-date verification.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", default="si-regime-exit-research.json")
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = run_regime_research(payload)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "period": report["period"],
                      "results": len(report["results"]), "regimes": len(report["regime_timeline"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
