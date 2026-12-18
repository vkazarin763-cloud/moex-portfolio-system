"""Deterministic, pre-registered strategy batch for roll-aware MOEX Si research."""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

from research.carver_moex.roll_audit import audit_roll_calendar
from research.autonomous_agent.regime_selector import REGIME_RULES, classify_market_regimes
from research.carver_moex.strategy_backtest_quarterly import (
    FINAM_FUTURES_SELL_RATE, SI_TICK_VALUE_RUB, _execution_cost,
    _sell_fee, _simulate, build_causal_series,
)

HYPOTHESES = {
    "trend_5": {"family": "time_series_momentum", "rule": "direction of close versus close 5 sessions ago"},
    "trend_20": {"family": "time_series_momentum", "rule": "direction of close versus close 20 sessions ago"},
    "trend_60": {"family": "time_series_momentum", "rule": "direction of close versus close 60 sessions ago"},
    "trend_120": {"family": "time_series_momentum", "rule": "direction of close versus close 120 sessions ago"},
    "breakout_10": {"family": "channel_breakout", "rule": "close breaks prior 10-session high/low"},
    "breakout_20": {"family": "channel_breakout", "rule": "close breaks prior 20-session high/low"},
    "breakout_55": {"family": "channel_breakout", "rule": "close breaks prior 55-session high/low"},
    "breakout_100": {"family": "channel_breakout", "rule": "close breaks prior 100-session high/low"},
    "ma_cross_5_20": {"family": "moving_average_trend", "rule": "5/20 simple moving-average cross"},
    "ma_cross_10_50": {"family": "moving_average_trend", "rule": "10/50 simple moving-average cross"},
    "ma_cross_20_60": {"family": "moving_average_trend", "rule": "20/60 simple moving-average cross"},
    "price_sma_20": {"family": "moving_average_trend", "rule": "long above and short below 20-session SMA"},
    "price_sma_50": {"family": "moving_average_trend", "rule": "long above and short below 50-session SMA"},
    "price_sma_100": {"family": "moving_average_trend", "rule": "long above and short below 100-session SMA"},
    "mean_reversion_10_z15": {"family": "mean_reversion", "rule": "fade 10-session z-score beyond +/-1.5"},
    "mean_reversion_20_z15": {"family": "mean_reversion", "rule": "fade 20-session z-score beyond +/-1.5"},
    "mean_reversion_20_z20": {"family": "mean_reversion", "rule": "fade 20-session z-score beyond +/-2.0"},
    "rsi_2_reversal": {"family": "oscillator_reversal", "rule": "RSI(2) below 10 long, above 90 short"},
    "rsi_5_reversal": {"family": "oscillator_reversal", "rule": "RSI(5) below 20 long, above 80 short"},
    "macd_12_26": {"family": "moving_average_momentum", "rule": "12/26 EMA MACD sign"},
    "vol_scaled_mom_20": {"family": "volatility_scaled_momentum", "rule": "20-session momentum only when absolute volatility-normalized score exceeds 0.5"},
    "vol_scaled_mom_60": {"family": "volatility_scaled_momentum", "rule": "60-session momentum only when absolute volatility-normalized score exceeds 0.5"},
    "dual_momentum_20_60": {"family": "time_series_momentum", "rule": "hold direction only when 20- and 60-session momentum agree"},
    "sma_slope_20": {"family": "moving_average_trend", "rule": "direction of 20-session SMA versus its value 5 sessions ago"},
    "mean_reversion_5_z15": {"family": "mean_reversion", "rule": "fade 5-session z-score beyond +/-1.5"},
}
TICK_SCENARIOS = (0.5, 1.0, 2.0)
OOS_FRACTION = 0.40
SELL_RATE = FINAM_FUTURES_SELL_RATE
MIN_REGIME_SESSIONS = 60
MIN_ACTIVE_SESSIONS = 20


def build_hypothesis_signals(rows: list[dict]) -> dict[str, list[int]]:
    """Build 25 fixed, close-only hypotheses. Signals are known at close and earn next-interval P/L."""
    closes = [float(row["adjusted_close"]) for row in rows]
    n = len(closes)
    result = {name: [0] * n for name in HYPOTHESES}
    ema12 = ema26 = None
    alpha12, alpha26 = 2 / 13, 2 / 27

    for i, close in enumerate(closes):
        # Recursive EMAs include today's close, which is available at signal time.
        ema12 = close if ema12 is None else alpha12 * close + (1-alpha12) * ema12
        ema26 = close if ema26 is None else alpha26 * close + (1-alpha26) * ema26
        if i >= 26:
            result["macd_12_26"][i] = (ema12 > ema26) - (ema12 < ema26)

        for horizon in (5, 20, 60, 120):
            if i >= horizon:
                result[f"trend_{horizon}"][i] = (close > closes[i-horizon]) - (close < closes[i-horizon])

        for horizon in (10, 20, 55, 100):
            if i >= horizon:
                prior = closes[i-horizon:i]
                result[f"breakout_{horizon}"][i] = (close > max(prior)) - (close < min(prior))

        for fast, slow in ((5, 20), (10, 50), (20, 60)):
            if i >= slow-1:
                fast_mean = statistics.mean(closes[i-fast+1:i+1])
                slow_mean = statistics.mean(closes[i-slow+1:i+1])
                result[f"ma_cross_{fast}_{slow}"][i] = (fast_mean > slow_mean) - (fast_mean < slow_mean)

        for horizon in (20, 50, 100):
            if i >= horizon-1:
                mean = statistics.mean(closes[i-horizon+1:i+1])
                result[f"price_sma_{horizon}"][i] = (close > mean) - (close < mean)

        for horizon, threshold, name in (
            (5, 1.5, "mean_reversion_5_z15"),
            (10, 1.5, "mean_reversion_10_z15"),
            (20, 1.5, "mean_reversion_20_z15"),
            (20, 2.0, "mean_reversion_20_z20"),
        ):
            if i >= horizon:
                window = closes[i-horizon+1:i+1]
                sd = statistics.stdev(window) if len(window) > 1 else 0.0
                z = (close-statistics.mean(window))/sd if sd else 0.0
                result[name][i] = -1 if z >= threshold else (1 if z <= -threshold else 0)

        # RSI based on the last N close-to-close changes; no future observations.
        for period, low, high, name in ((2, 10, 90, "rsi_2_reversal"), (5, 20, 80, "rsi_5_reversal")):
            if i >= period:
                changes = [closes[j]-closes[j-1] for j in range(i-period+1, i+1)]
                gains = sum(max(x, 0.0) for x in changes)/period
                losses = sum(max(-x, 0.0) for x in changes)/period
                rsi = 100.0 if losses == 0 and gains > 0 else (50.0 if losses == 0 else 100-100/(1+gains/losses))
                result[name][i] = 1 if rsi < low else (-1 if rsi > high else 0)

        for horizon in (20, 60):
            if i >= horizon:
                returns = [math.log(closes[j]/closes[j-1]) for j in range(i-horizon+1, i+1)]
                vol = statistics.stdev(returns) if len(returns) > 1 else 0.0
                score = math.log(close/closes[i-horizon])/(vol*math.sqrt(horizon)) if vol else 0.0
                result[f"vol_scaled_mom_{horizon}"][i] = (1 if score > 0.5 else (-1 if score < -0.5 else 0))

        if i >= 60:
            m20 = (close > closes[i-20]) - (close < closes[i-20])
            m60 = (close > closes[i-60]) - (close < closes[i-60])
            result["dual_momentum_20_60"][i] = m20 if m20 == m60 else 0

        if i >= 24:
            today_sma = statistics.mean(closes[i-19:i+1])
            prior_sma = statistics.mean(closes[i-24:i-4])
            result["sma_slope_20"][i] = (today_sma > prior_sma) - (today_sma < prior_sma)

    return result

def _regime_strategy_matrix(series, signal, regimes, ticks, start, sell_rate):
    rows, dates, indexes = series["rows"], series["dates"], series["indexes"]
    buckets = {}
    old_position = signal[start-1] if start > 0 else 0
    for i in range(start, len(rows)-1):
        regime = regimes[i]["composite_regime"]
        row, day, next_day = rows[i], dates[i], dates[i+1]
        new_position = signal[i]
        commission, tick_cost, _ = _execution_cost(old_position, new_position, row, indexes, day, ticks, sell_rate)
        contract = row["active_after_close"]
        price = float(indexes[contract][day]["close"])
        next_price = float(indexes[contract][next_day]["close"])
        gross = new_position * (next_price-price)
        net = gross - commission - tick_cost
        if regime != "insufficient_history":
            b = buckets.setdefault(regime, {"sessions": 0, "active_sessions": 0, "gross_pnl_rub_per_contract": 0.0,
                "commission_rub_per_contract": 0.0, "tick_cost_rub_per_contract": 0.0, "net_pnl_rub_per_contract": 0.0,
                "positive_net_sessions": 0})
            b["sessions"] += 1
            b["active_sessions"] += int(new_position != 0)
            b["gross_pnl_rub_per_contract"] += gross
            b["commission_rub_per_contract"] += commission
            b["tick_cost_rub_per_contract"] += tick_cost
            b["net_pnl_rub_per_contract"] += net
            b["positive_net_sessions"] += int(net > 0)
        old_position = new_position

    # Match _simulate: final liquidation costs belong to the final held interval.
    if len(rows) > start+1:
        regime = regimes[-2]["composite_regime"]
        if regime != "insufficient_history" and regime in buckets:
            position = old_position
            final_row, final_day = rows[-1], dates[-1]
            contract = final_row["active_after_close"]
            close = float(indexes[contract][final_day]["close"])
            fee = _sell_fee(close, max(position, 0), sell_rate)
            tick = abs(position) * ticks * SI_TICK_VALUE_RUB
            b = buckets[regime]
            b["commission_rub_per_contract"] += fee
            b["tick_cost_rub_per_contract"] += tick
            b["net_pnl_rub_per_contract"] -= fee + tick

    matrix = {}
    for regime, values in sorted(buckets.items()):
        matrix[regime] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in values.items()}
    return matrix


def select_research_candidates(matrix_by_strategy):
    """Conservative descriptive selector; never routes orders or claims statistical proof."""
    regimes = sorted({regime for matrix in matrix_by_strategy.values() for regime in matrix})
    decisions = {}
    for regime in regimes:
        eligible = []
        for strategy, matrix in matrix_by_strategy.items():
            item = matrix.get(regime)
            if not item:
                continue
            if (item["sessions"] >= MIN_REGIME_SESSIONS
                and item["active_sessions"] >= MIN_ACTIVE_SESSIONS
                and item["net_pnl_rub_per_contract"] > 0):
                eligible.append((item["net_pnl_rub_per_contract"] / item["sessions"], strategy, item))
        if eligible:
            eligible.sort(reverse=True)
            expectancy, winner, stats = eligible[0]
            decisions[regime] = {"decision": "research_candidate", "strategy": winner,
                "net_pnl_per_regime_session_rub": round(expectancy, 2),
                "sessions": stats["sessions"], "active_sessions": stats["active_sessions"],
                "note": "Positive net historical result after modeled costs; requires walk-forward confirmation. Not a trade signal."}
        else:
            decisions[regime] = {"decision": "no_selection", "strategy": None,
                "note": "Insufficient sample or no positive net result after modeled costs."}
    return decisions


def _trade_log(series, signal, start, ticks):
    rows, dates, indexes = series["rows"], series["dates"], series["indexes"]
    trades, active = [], None
    for i in range(max(start, 0), len(rows)-1):
        side, day, next_day = signal[i], dates[i], dates[i+1]
        contract = rows[i]["active_after_close"]
        price, next_price = float(indexes[contract][day]["close"]), float(indexes[contract][next_day]["close"])
        pnl = side * (next_price-price) if side else 0.0
        if active and side != active["side"]:
            active["exit_date"], active["holding_sessions"] = day.isoformat(), i-active["start_index"]
            trades.append(active)
            active = None
        if side and active is None:
            active = {"side": side, "entry_date": day.isoformat(), "start_index": i, "gross_pnl_rub_per_contract": 0.0}
        if side and active:
            active["gross_pnl_rub_per_contract"] += pnl
    if active:
        active["exit_date"], active["holding_sessions"] = dates[-1].isoformat(), len(rows)-1-active["start_index"]
        trades.append(active)
    for trade in trades:
        trade.pop("start_index", None)
        trade["direction"] = "LONG" if trade.pop("side") > 0 else "SHORT"
        trade["gross_pnl_rub_per_contract"] = round(trade["gross_pnl_rub_per_contract"], 2)
        trade["costs_included_in_trade_pnl"] = False
        trade["cost_scenario_ticks_per_side"] = ticks
    return trades


def run_batch(payload: dict, tick_scenarios=TICK_SCENARIOS) -> dict:
    audit = audit_roll_calendar(payload, expiry_buffer_days=7)
    series = build_causal_series(payload, audit)
    signals = build_hypothesis_signals(series["rows"])
    regimes = classify_market_regimes(series["rows"])
    oos_start = max(61, int(len(series["rows"]) * (1-OOS_FRACTION)))
    sim_start = max(0, oos_start-1)
    results, trade_logs = [], {}
    matrices = {}
    highest_cost = max(tick_scenarios)
    for name, signal in signals.items():
        for ticks in tick_scenarios:
            metrics = _simulate(series, signal, float(ticks), sim_start, SELL_RATE)
            results.append({"hypothesis_id": name, "family": HYPOTHESES[name]["family"],
                "rule": HYPOTHESES[name]["rule"], "sample": "last_40pct_out_of_sample",
                "ticks_per_side": float(ticks), **metrics})
            trade_logs[f"{name}|{ticks}"] = _trade_log(series, signal, sim_start, float(ticks))
            if float(ticks) == float(highest_cost):
                matrices[name] = _regime_strategy_matrix(series, signal, regimes, float(ticks), sim_start, SELL_RATE)
    ranked = sorted([x for x in results if x["ticks_per_side"] == highest_cost],
                    key=lambda x: x["net_pnl_rub_per_contract"], reverse=True)
    for row in ranked:
        row["decision"] = ("advance_to_robustness" if row["net_pnl_rub_per_contract"] > 0 and row["trading_days"] >= 100
                           else "reject_or_inconclusive")
        capital = 50000.0
        pnl = float(row["net_pnl_rub_per_contract"])
        drawdown = float(row["max_drawdown_rub_per_contract"])
        years = max((len(series["rows"]) - oos_start) / 252.0, 1/252.0)
        trade_key = row["hypothesis_id"] + "|" + str(float(highest_cost))
        trades = trade_logs.get(trade_key, [])
        gross_trades = [float(t["gross_pnl_rub_per_contract"]) for t in trades]
        gross_total = sum(gross_trades)
        best_trade = max(gross_trades, default=0.0)
        row["reference_account_50000_rub"] = {
            "net_pnl_pct_of_starting_capital": round(100*pnl/capital, 2),
            "simple_annualized_return_pct": round(100*pnl/capital/years, 2),
            "max_drawdown_pct_of_starting_capital": round(100*drawdown/capital, 2),
            "drawdown_budget_25pct_consumed_pct": round(100*drawdown/(capital*0.25), 2),
            "trade_count": len(trades),
            "largest_gross_trade_pct_of_total_gross_profit": round(100*best_trade/gross_total, 1) if gross_total > 0 else None,
            "net_pnl_after_removing_largest_gross_trade_rub": round(pnl-best_trade, 2) if gross_trades else None,
            "one_contract_affordability": "unknown_initial_margin_not_in_dataset",
            "status": "illustrative_one_contract_pnl_divided_by_50000_not_a_backtested_account_return"
        }
    walk_forward = {str(float(highest_cost)): _walk_forward_regime_evaluation(series, signals, regimes, float(highest_cost), SELL_RATE)}
    return {
        "schema_version": 2, "agent": "autonomous_moex_strategy_batch", "status": "research_only",
        "instrument": "Si quarterly futures",
        "strategy_count": len(HYPOTHESES),
        "signal_data_policy": "All 25 hypotheses use adjusted daily closes only; no OHLC, volume, or unavailable fields are inferred.",
        "period": {"from": series["first_date"], "to": series["last_date"]}, "bars": len(series["rows"]),
        "hypotheses": HYPOTHESES,
        "pre_registration": {"oos_fraction": OOS_FRACTION, "oos_start": series["dates"][oos_start].isoformat(),
            "roll_expiry_buffer_days": 7, "tick_cost_scenarios_per_side": list(tick_scenarios),
            "finam_sell_commission_rate": SELL_RATE, "buy_commission_rate": 0.0, "parameters_optimized": False},
        "market_regime_rules": REGIME_RULES,
        "regime_strategy_matrix_at_highest_cost": matrices,
        "regime_research_selection": select_research_candidates(matrices),
        "walk_forward_regime_evaluation": walk_forward,
        "regime_timeline": regimes,
        "results": results, "ranking_at_highest_cost": ranked, "trade_log": trade_logs,
        "reference_account_scenario": {
            "starting_capital_rub": 50000,
            "position_assumption": "one Si contract, no compounding or fractional contracts",
            "return_denominator": "starting capital of 50,000 RUB",
            "drawdown_budget_reference_pct": 25,
            "critical_caveat": "Per-contract P/L translation only. Initial margin and intraday margin changes are absent, so affordability and true account return cannot be established."
        },
        "interpretation_limits": [
            "One contract family only; not a diversified portfolio.",
            "The 25 candidates are a broad exploratory batch, not 25 independent proven edges; selection among many candidates increases multiple-testing risk.",
            "All signal rules are close-only proxies; intraday OHLC, volume, ATR, and order-book effects are not used.",
            "Daily OHLCV cannot identify realized spread or market impact; tick scenarios are proxies.",
            "Per-contract point P/L is not account return; margin, taxes and capital sizing are excluded.",
            "A positive result is only eligible for walk-forward robustness work, never live deployment.",
            "No funding/carry component is modeled for quarterly Si futures.",
            "Regime selection is descriptive and research-only; it is not statistically validated and cannot send orders.",
        ],
    }



WALK_FORWARD_TRAIN_SESSIONS = 252
WALK_FORWARD_TEST_SESSIONS = 63
WALK_FORWARD_MIN_REGIME_SESSIONS = 30
WALK_FORWARD_MIN_ACTIVE_SESSIONS = 8


def _choose_trend_breakout_mapping(daily, regimes, start, end):
    """Use only training observations: breakout must beat the trend baseline; otherwise stay trend or flat."""
    mapping = {}
    regime_names = {regimes[i]["composite_regime"] for i in range(start, end)} - {"insufficient_history"}
    for regime in regime_names:
        stats = {}
        for name in ("trend_20", "breakout_20"):
            vals = [daily[name][i] for i in range(start, end)
                    if i in daily[name] and regimes[i]["composite_regime"] == regime]
            active = sum(position != 0 for _, position in vals)
            stats[name] = (sum(pnl for pnl, _ in vals), len(vals), active)
        trend_pnl, trend_sessions, trend_active = stats["trend_20"]
        breakout_pnl, breakout_sessions, breakout_active = stats["breakout_20"]
        trend_ok = trend_sessions >= WALK_FORWARD_MIN_REGIME_SESSIONS and trend_active >= WALK_FORWARD_MIN_ACTIVE_SESSIONS
        breakout_ok = breakout_sessions >= WALK_FORWARD_MIN_REGIME_SESSIONS and breakout_active >= WALK_FORWARD_MIN_ACTIVE_SESSIONS
        if breakout_ok and breakout_pnl > 0 and (not trend_ok or breakout_pnl > trend_pnl):
            mapping[regime] = "breakout_20"
        elif trend_ok and trend_pnl > 0:
            mapping[regime] = "trend_20"
        else:
            mapping[regime] = None
    return mapping


def _walk_forward_regime_evaluation(series, signals, regimes, ticks, sell_rate):
    """Choose a regime mapping on past data and freeze it for the next test block."""
    rows, dates, indexes = series["rows"], series["dates"], series["indexes"]
    warmup, n = 121, len(rows)
    daily = {name: {} for name in signals}
    for name, signal in signals.items():
        old = signal[warmup-1]
        for i in range(warmup, n-1):
            row, day, nxt = rows[i], dates[i], dates[i+1]
            new = signal[i]
            fee, slip, _ = _execution_cost(old, new, row, indexes, day, ticks, sell_rate)
            sec = row["active_after_close"]
            pnl = new * (float(indexes[sec][nxt]["close"])-float(indexes[sec][day]["close"]))-fee-slip
            daily[name][i] = (pnl, new)
            old = new
        if n-2 in daily[name]:
            sec = rows[-1]["active_after_close"]
            close = float(indexes[sec][dates[-1]]["close"])
            pnl, pos = daily[name][n-2]
            daily[name][n-2] = (pnl-_sell_fee(close, max(old, 0), sell_rate)-abs(old)*ticks*SI_TICK_VALUE_RUB, pos)

    adaptive, fixed = [], {name: [] for name in signals}
    two_strategy_switch = []
    folds, cursor, old = [], warmup + WALK_FORWARD_TRAIN_SESSIONS, 0
    switch_position = 0
    while cursor < n-1:
        end = min(cursor+WALK_FORWARD_TEST_SESSIONS, n-1)
        start = max(warmup, cursor-WALK_FORWARD_TRAIN_SESSIONS)
        mapping = {}
        for regime in {regimes[i]["composite_regime"] for i in range(start, cursor)}-{"insufficient_history"}:
            candidates = []
            for name in signals:
                vals = [daily[name][i] for i in range(start, cursor) if i in daily[name] and regimes[i]["composite_regime"] == regime]
                if len(vals) >= WALK_FORWARD_MIN_REGIME_SESSIONS and sum(p != 0 for _, p in vals) >= WALK_FORWARD_MIN_ACTIVE_SESSIONS:
                    total = sum(v for v, _ in vals)
                    if total > 0:
                        candidates.append((total/len(vals), name))
            if candidates:
                mapping[regime] = max(candidates)[1]
        fold_adaptive, fold_fixed = [], {name: [] for name in signals}
        fold_switch = []
        switch_mapping = _choose_trend_breakout_mapping(daily, regimes, start, cursor)
        switch_old = switch_position
        fold_adaptive_active = 0
        fold_fixed_active = {name: 0 for name in signals}
        regime_stats = {}
        selected_days = {name: 0 for name in signals}
        no_selection_days = 0
        for i in range(cursor, end):
            regime = regimes[i]["composite_regime"]
            chosen = mapping.get(regime)
            new = signals[chosen][i] if chosen else 0
            row, day, nxt = rows[i], dates[i], dates[i+1]
            fee, slip, _ = _execution_cost(old, new, row, indexes, day, ticks, sell_rate)
            sec = row["active_after_close"]
            pnl = new*(float(indexes[sec][nxt]["close"])-float(indexes[sec][day]["close"]))-fee-slip
            adaptive.append(pnl)
            fold_adaptive.append(pnl)
            fold_adaptive_active += int(new != 0)
            if chosen:
                selected_days[chosen] += 1
            else:
                no_selection_days += 1
            bucket = regime_stats.setdefault(regime, {"sessions": 0, "selected_strategy": mapping.get(regime),
                "active_sessions": 0, "net_pnl_rub_per_contract": 0.0})
            bucket["sessions"] += 1
            bucket["active_sessions"] += int(new != 0)
            bucket["net_pnl_rub_per_contract"] += pnl
            switch_name = switch_mapping.get(regime)
            switch_new = signals[switch_name][i] if switch_name else 0
            switch_fee, switch_slip, _ = _execution_cost(switch_old, switch_new, row, indexes, day, ticks, sell_rate)
            switch_pnl = switch_new * (float(indexes[sec][nxt]["close"])-float(indexes[sec][day]["close"])) - switch_fee - switch_slip
            two_strategy_switch.append(switch_pnl)
            fold_switch.append(switch_pnl)
            switch_old = switch_new
            old = new
            for name in signals:
                value = daily[name][i][0]
                fixed[name].append(value)
                fold_fixed[name].append(value)
                fold_fixed_active[name] += int(daily[name][i][1] != 0)
        def fold_summary(values, active_sessions):
            return {"net_pnl_rub_per_contract": round(sum(values), 2),
                    "active_sessions": active_sessions}
        folds.append({"train_from": dates[start].isoformat(), "train_to": dates[cursor-1].isoformat(),
                      "test_from": dates[cursor].isoformat(), "test_to": dates[end-1].isoformat(),
                      "selected_strategy_by_regime": mapping, "test_sessions": end-cursor,
                      "adaptive": fold_summary(fold_adaptive, fold_adaptive_active),
                      "trend20_breakout_switch": fold_summary(fold_switch, sum(1 for i in range(cursor, end) if switch_mapping.get(regimes[i]["composite_regime"]) and signals[switch_mapping[regimes[i]["composite_regime"]]][i] != 0)),
                      "trend20_breakout_mapping": switch_mapping,
                      "fixed_strategies": {name: fold_summary(values, fold_fixed_active[name]) for name, values in fold_fixed.items()},
                      "selected_strategy_days": selected_days, "no_selection_days": no_selection_days,
                      "by_regime": {name: {**values, "net_pnl_rub_per_contract": round(values["net_pnl_rub_per_contract"], 2)}
                                    for name, values in regime_stats.items()}})
        switch_position = switch_old
        cursor = end

    # Charge liquidation of the adaptive selector's final position, matching fixed-strategy accounting.
    if adaptive and old:
        final_row, final_day = rows[-1], dates[-1]
        final_sec = final_row["active_after_close"]
        final_close = float(indexes[final_sec][final_day]["close"])
        adaptive[-1] -= _sell_fee(final_close, max(old, 0), sell_rate) + abs(old)*ticks*SI_TICK_VALUE_RUB

    if two_strategy_switch and switch_position:
        final_row, final_day = rows[-1], dates[-1]
        final_sec = final_row["active_after_close"]
        final_close = float(indexes[final_sec][final_day]["close"])
        two_strategy_switch[-1] -= _sell_fee(final_close, max(switch_position, 0), sell_rate) + abs(switch_position)*ticks*SI_TICK_VALUE_RUB

    def summary(values):
        equity = peak = dd = 0.0
        for value in values:
            equity += value
            peak = max(peak, equity)
            dd = max(dd, peak-equity)
        return {"sessions": len(values), "net_pnl_rub_per_contract": round(sum(values), 2),
                "max_drawdown_rub_per_contract": round(dd, 2)}
    comparison = {"adaptive_regime_selector": summary(adaptive),
                  "trend20_breakout_switch": summary(two_strategy_switch)}
    comparison.update({name: summary(values) for name, values in fixed.items()})
    return {"method": "rolling_252_session_training_frozen_mapping_next_63_session_block",
            "training_sessions": WALK_FORWARD_TRAIN_SESSIONS,
            "test_block_sessions": WALK_FORWARD_TEST_SESSIONS,
            "minimum_training_regime_sessions": WALK_FORWARD_MIN_REGIME_SESSIONS,
            "minimum_training_active_sessions": WALK_FORWARD_MIN_ACTIVE_SESSIONS,
            "cost_ticks_per_side": ticks, "folds": folds, "comparison": comparison,
            "selection_bias_control": "Mappings for each test block are learned only from earlier sessions and frozen before that block.",
            "two_strategy_switch_rule": "Per regime, select Breakout 20 only when its positive training net P/L exceeds Trend 20; otherwise select Trend 20 when its training net P/L is positive; otherwise stay flat. Minimum 30 regime sessions and 8 active sessions.",
            "limitations": ["Daily close execution and tick-cost proxies are approximate.",
                            "Per-contract P/L is not account return; capital sizing, margin, taxes and carry are excluded."]}

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="MOEX ISS raw quarterly-contract JSON")
    parser.add_argument("--output", default="autonomous-strategy-batch.json")
    args = parser.parse_args()
    report = run_batch(json.loads(Path(args.input).read_text(encoding="utf-8")))
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({"period": report["period"], "oos_start": report["pre_registration"]["oos_start"],
        "ranked": report["ranking_at_highest_cost"], "regime_selection": report["regime_research_selection"],
        "trade_log_groups": len(report["trade_log"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
