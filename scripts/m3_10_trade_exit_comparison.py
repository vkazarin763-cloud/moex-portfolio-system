#!/usr/bin/env python3
"""M3.10 per-trade exit comparison on public MOEX ISS daily candles.

Compares Donchian20 baseline exits, ATR 1.5x stop / 2R target, and a
structure-aware stop beyond a 10-bar swing. Signals at close[t] execute at
open[t+1]. Research only; this is not a portfolio or live-trading system.
"""
from __future__ import annotations
import csv, json, sys
from collections import defaultdict
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

try:
    from m2_backtest import MAX_INSTRUMENTS, MIN_BARS, FEE_BPS, SLIPPAGE_BPS, audit_price_data, load_candidates, load_history, strategy_positions
    from trade_risk import TradePlan, calculate_atr, make_trade_plan, resolve_exit
except ImportError:
    from scripts.m2_backtest import MAX_INSTRUMENTS, MIN_BARS, FEE_BPS, SLIPPAGE_BPS, audit_price_data, load_candidates, load_history, strategy_positions
    from scripts.trade_risk import TradePlan, calculate_atr, make_trade_plan, resolve_exit

ATR_PERIOD = 14
COST_BPS_PER_SIDE = FEE_BPS + SLIPPAGE_BPS
STOP_ATR = 1.5
REWARD_R = 2.0
# Illustrative fixed per-trade risk budget; configurable, not account capital.
RISK_BUDGET_RUB = 1000.0
SWING_LOOKBACK = 10
SWING_BUFFER_ATR = 0.25
MIN_OOS_BARS = 60
VARIANTS = ("baseline_signal_exit", "atr_1_5x_1R", "atr_1_5x_1_5R", "atr_1_5x_2R", "atr_1_5x_3R", "atr_1_5x_5R", "atr_1_5x_trailing_2ATR", "adaptive_swing_2R")


def make_adaptive_plan(side: str, entry: float, atr: float, prior_bars: list[dict[str, Any]]) -> TradePlan:
    """Stop beyond both ATR distance and recent swing structure."""
    if len(prior_bars) < SWING_LOOKBACK:
        raise ValueError("insufficient completed bars for swing structure")
    sample = prior_bars[-SWING_LOOKBACK:]
    if side == "LONG":
        swing = min(float(b["low"]) for b in sample) - SWING_BUFFER_ATR * atr
        stop = min(entry - STOP_ATR * atr, swing)
        target = entry + (entry - stop) * REWARD_R
    elif side == "SHORT":
        swing = max(float(b["high"]) for b in sample) + SWING_BUFFER_ATR * atr
        stop = max(entry + STOP_ATR * atr, swing)
        target = entry - (stop - entry) * REWARD_R
    else:
        raise ValueError("side must be LONG or SHORT")
    if min(entry, stop, target) <= 0:
        raise ValueError("non-positive adaptive stop or target")
    risk, reward = abs(entry - stop), abs(target - entry)
    return TradePlan(side, entry, stop, target, risk, reward, reward / risk)


def close_at_price(plan: TradePlan, price: float, reason: str) -> dict[str, Any]:
    gross = price - plan.entry if plan.side == "LONG" else plan.entry - price
    costs = (plan.entry + price) * COST_BPS_PER_SIDE / 10000.0
    net = gross - costs
    return {"side": plan.side, "entry": plan.entry, "exit": price, "exit_reason": reason,
            "gross_pnl_per_unit": gross, "net_pnl_per_unit": net,
            "net_return_pct": net / plan.entry * 100.0,
            "risk_per_unit": plan.risk_per_unit,
            "planned_reward_per_unit": plan.reward_per_unit,
            "planned_rr": plan.risk_reward, "realized_r": net / plan.risk_per_unit,
            "stop_price": plan.stop, "target_price": plan.target}


def _exit_record(plan: TradePlan, hit) -> dict[str, Any]:
    return {"side": plan.side, "entry": plan.entry, "exit": hit.exit_price,
            "exit_reason": hit.exit_reason, "gross_pnl_per_unit": hit.gross_pnl_per_unit,
            "net_pnl_per_unit": hit.net_pnl_per_unit, "net_return_pct": hit.net_return_pct,
            "risk_per_unit": plan.risk_per_unit,
            "planned_reward_per_unit": plan.reward_per_unit,
            "planned_rr": plan.risk_reward, "realized_r": hit.realized_r,
            "stop_price": plan.stop, "target_price": plan.target}


def apply_ruble_risk_budget(trades: list[dict[str, Any]], risk_budget_rub: float = RISK_BUDGET_RUB) -> None:
    """Attach hypothetical ruble sizing; fractional units are analytical, not executable lots."""
    if risk_budget_rub <= 0:
        raise ValueError("risk_budget_rub must be positive")
    for trade in trades:
        entry = float(trade["entry"])
        side = trade["side"]
        risk_per_unit = float(trade["risk_per_unit"])
        stop_price = entry - risk_per_unit if side == "LONG" else entry + risk_per_unit
        stop_cost_per_unit = (entry + stop_price) * COST_BPS_PER_SIDE / 10000.0
        risk_cost_per_unit = risk_per_unit + stop_cost_per_unit
        units = risk_budget_rub / risk_cost_per_unit
        target_distance = trade.get("planned_reward_per_unit")
        if target_distance is None:
            target_price = None
            planned_profit = None
        else:
            target_distance = float(target_distance)
            target_price = entry + target_distance if side == "LONG" else entry - target_distance
            target_cost_per_unit = (entry + target_price) * COST_BPS_PER_SIDE / 10000.0
            planned_profit = round(units * (target_distance - target_cost_per_unit), 2)
        trade.update({
            "risk_budget_rub": round(risk_budget_rub, 2),
            "theoretical_units": round(units, 6),
            "position_notional_rub": round(units * entry, 2),
            "planned_loss_at_stop_rub_including_costs": round(units * risk_cost_per_unit, 2),
            "planned_profit_at_target_rub_net_estimate": planned_profit,
            "realized_pnl_rub": round(units * float(trade["net_pnl_per_unit"]), 2),
        })


def simulate_variant(bars: list[dict[str, Any]], signals: list[int], start: int, end: int, variant: str) -> dict[str, Any]:
    """One position per instrument. Signal at close[i] executes at open[i+1]."""
    trades = []
    position = None
    invalid_plans = 0
    for i in range(max(start, ATR_PERIOD + 1), min(end - 1, len(bars) - 1)):
        next_bar = bars[i + 1]
        desired = int(signals[i])
        closed_intraday = False
        if position is not None:
            # Signal exit fills at the next open, before that day's high/low.
            if desired != position["direction"]:
                trade = close_at_price(position["plan"], float(next_bar["open"]), "SIGNAL_EXIT")
                trade.update({"entry_date": position.get("entry_date", ""), "exit_date": next_bar.get("date", "")})
                if variant == "atr_1_5x_trailing_2ATR":
                    trade.update({"risk_per_unit": position["initial_risk"], "planned_reward_per_unit": None,
                                  "planned_rr": None, "realized_r": trade["net_pnl_per_unit"] / position["initial_risk"],
                                  "target_price": None})
                trades.append(trade)
                position = None
            elif variant != "baseline_signal_exit":
                if variant == "atr_1_5x_trailing_2ATR":
                    # Update from completed bars only; next_bar is still in the future.
                    atr_now = calculate_atr(bars[:i + 1], ATR_PERIOD)
                    completed = bars[position["entry_index"]:i + 1]
                    if completed:
                        if position["plan"].side == "LONG":
                            peak = max(float(b["high"]) for b in completed)
                            tightened = max(position["plan"].stop, peak - 2.0 * atr_now)
                        else:
                            trough = min(float(b["low"]) for b in completed)
                            tightened = min(position["plan"].stop, trough + 2.0 * atr_now)
                        if tightened > 0 and ((position["plan"].side == "LONG" and tightened < peak) or (position["plan"].side == "SHORT" and tightened > trough)):
                            position["plan"] = replace(position["plan"], stop=tightened,
                                risk_per_unit=max(abs(position["plan"].entry-tightened), 1e-9),
                                risk_reward=position["plan"].reward_per_unit/max(abs(position["plan"].entry-tightened), 1e-9))
                hit = resolve_exit(position["plan"], next_bar, COST_BPS_PER_SIDE)
                if hit is not None:
                    trade = _exit_record(position["plan"], hit)
                    trade.update({"entry_date": position.get("entry_date", ""), "exit_date": next_bar.get("date", "")})
                    if variant == "atr_1_5x_trailing_2ATR":
                        trade.update({"risk_per_unit": position["initial_risk"], "planned_reward_per_unit": None,
                                      "planned_rr": None, "realized_r": trade["net_pnl_per_unit"] / position["initial_risk"],
                                      "target_price": None})
                    trades.append(trade)
                    position = None
                    closed_intraday = True
        # After an intraday stop/target, a new position cannot be opened
        # retroactively at the same session's open. Wait for the next signal bar.
        # Re-entry is allowed only on a fresh signal transition (or at the window start).
        # A stop/target must not create extra entries while the original signal persists.
        new_signal = desired != 0 and (i == start or int(signals[i - 1]) != desired)
        if position is None and new_signal and not closed_intraday:
            side = "LONG" if desired > 0 else "SHORT"
            entry = float(next_bar["open"])
            try:
                atr = calculate_atr(bars[:i + 1], ATR_PERIOD)
                if variant == "baseline_signal_exit":
                    # Baseline uses ATR only as a neutral R-normalization reference;
                    # no stop/target is enforced and a negative hypothetical target
                    # must not suppress a valid baseline trade.
                    risk = atr * STOP_ATR
                    stop = entry - risk if side == "LONG" else entry + risk
                    target = entry + risk * REWARD_R if side == "LONG" else entry - risk * REWARD_R
                    plan = TradePlan(side, entry, stop, target, risk, risk * REWARD_R, REWARD_R)
                elif variant.startswith("atr_1_5x_") and variant != "atr_1_5x_trailing_2ATR":
                    reward_token = variant.removeprefix("atr_1_5x_").removesuffix("R")
                    reward_multiple = float(reward_token.replace("_", "."))
                    plan = make_trade_plan(side, entry, atr, STOP_ATR, reward_multiple)
                elif variant == "atr_1_5x_trailing_2ATR":
                    risk = STOP_ATR * atr
                    stop = entry - risk if side == "LONG" else entry + risk
                    target = entry + risk * 10000 if side == "LONG" else max(0.000001, entry - risk * 0.999999)
                    plan = TradePlan(side, entry, stop, target, risk, 0.0, 0.0)
                elif variant == "adaptive_swing_2R":
                    plan = make_adaptive_plan(side, entry, atr, bars[:i + 1])
                else:
                    raise ValueError(f"unknown variant: {variant}")
            except ValueError:
                invalid_plans += 1
                continue
            position = {"direction": desired, "plan": plan, "entry_index": i + 1, "entry_date": next_bar.get("date", ""), "initial_risk": plan.risk_per_unit}
            # For a fresh entry, today's high/low is after the opening fill.
            if variant != "baseline_signal_exit":
                hit = resolve_exit(plan, next_bar, COST_BPS_PER_SIDE)
                if hit is not None:
                    trade = _exit_record(plan, hit)
                    trade.update({"entry_date": next_bar.get("date", ""), "exit_date": next_bar.get("date", "")})
                    if variant == "atr_1_5x_trailing_2ATR":
                        trade.update({"risk_per_unit": position["initial_risk"], "planned_reward_per_unit": None,
                                      "planned_rr": None, "realized_r": trade["net_pnl_per_unit"] / position["initial_risk"],
                                      "target_price": None})
                    trades.append(trade)
                    position = None
    if position is not None:
        final_close = float(bars[min(end - 1, len(bars) - 1)]["close"])
        trade = close_at_price(position["plan"], final_close, "WINDOW_END")
        trade.update({"entry_date": position.get("entry_date", ""), "exit_date": bars[min(end - 1, len(bars) - 1)].get("date", "")})
        if variant == "atr_1_5x_trailing_2ATR":
            trade.update({"risk_per_unit": position["initial_risk"], "planned_reward_per_unit": None,
                          "planned_rr": None, "realized_r": trade["net_pnl_per_unit"] / position["initial_risk"],
                          "target_price": None})
        trades.append(trade)
    apply_ruble_risk_budget(trades)
    return {"trades": trades, "invalid_plans": invalid_plans}


def summarize(trades: list[dict[str, Any]]) -> dict[str, Any]:
    if not trades:
        return {"trade_count": 0, "win_rate_pct": None, "mean_net_return_pct": None,
                "median_net_return_pct": None, "avg_win_pct": None, "avg_loss_pct": None,
                "profit_factor": None, "expectancy_pct": None, "mean_realized_r": None,
                "exit_reasons": {}, "mean_realized_pnl_rub": None,
                "mean_position_notional_rub": None, "mean_planned_profit_at_target_rub": None}
    returns = [float(t["net_return_pct"]) for t in trades]
    wins, losses = [x for x in returns if x > 0], [x for x in returns if x < 0]
    gross_profit, gross_loss = sum(wins), abs(sum(losses))
    reasons = defaultdict(int)
    for trade in trades:
        reasons[trade["exit_reason"]] += 1
    ordered = sorted(returns)
    middle = len(ordered) // 2
    median = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    return {"trade_count": len(trades), "win_rate_pct": round(len(wins) / len(trades) * 100, 3),
            "mean_net_return_pct": round(sum(returns) / len(returns), 5),
            "median_net_return_pct": round(median, 5),
            "avg_win_pct": round(sum(wins) / len(wins), 5) if wins else None,
            "avg_loss_pct": round(sum(losses) / len(losses), 5) if losses else None,
            "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss else None,
            "expectancy_pct": round(sum(returns) / len(returns), 5),
            "mean_realized_r": round(sum(float(t["realized_r"]) for t in trades) / len(trades), 4),
            "exit_reasons": dict(sorted(reasons.items())),
            "mean_realized_pnl_rub": round(sum(float(t.get("realized_pnl_rub", 0.0)) for t in trades) / len(trades), 2),
            "mean_position_notional_rub": round(sum(float(t.get("position_notional_rub", 0.0)) for t in trades) / len(trades), 2),
            "mean_planned_profit_at_target_rub": round(sum(float(v) for t in trades if (v := t.get("planned_profit_at_target_rub_net_estimate")) is not None) / max(1, sum(1 for t in trades if t.get("planned_profit_at_target_rub_net_estimate") is not None)), 2) if any(t.get("planned_profit_at_target_rub_net_estimate") is not None for t in trades) else None}


def summarize_by_side(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Report LONG and SHORT independently; do not hide side-specific results in a pooled mean."""
    return {
        side: summarize([trade for trade in trades if trade.get("side") == side])
        for side in ("LONG", "SHORT")
    }


def run_experiment(histories: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    per_window = []
    combined = {v: [] for v in VARIANTS}
    for symbol, bars in sorted(histories.items()):
        split = int(len(bars) * 0.70)
        oos_length = len(bars) - split
        if oos_length < MIN_OOS_BARS:
            continue
        signals = strategy_positions(bars, "donchian_20")
        for window_idx in range(3):
            start = split + oos_length * window_idx // 3
            end = split + oos_length * (window_idx + 1) // 3
            if end - start < 15:
                continue
            row = {"symbol": symbol, "window": window_idx + 1,
                   "start": bars[start]["date"], "end": bars[end - 1]["date"], "variants": {}}
            for variant in VARIANTS:
                result = simulate_variant(bars, signals, start, end, variant)
                for trade_number, trade in enumerate(result["trades"], start=1):
                    trade.update({"symbol": symbol, "window": window_idx + 1, "variant": variant, "trade_number": trade_number})
                combined[variant].extend(result["trades"])
                row["variants"][variant] = {**summarize(result["trades"]),
                                             "invalid_plans": result["invalid_plans"],
                                             "by_side": summarize_by_side(result["trades"])}
            per_window.append(row)
    trade_journal = [trade for variant_trades in combined.values() for trade in variant_trades]
    return {"per_window": per_window, "trade_journal": trade_journal,
            "summary": {name: {**summarize(trades), "by_side": summarize_by_side(trades)}
                        for name, trades in combined.items()},
            "instruments_tested": len({r["symbol"] for r in per_window}),
            "window_count": len(per_window)}


def load_clean_histories():
    histories, audits = {}, {}
    for item in load_candidates()[:MAX_INSTRUMENTS]:
        bars = load_history(item)
        if len(bars) < MIN_BARS:
            continue
        audit = audit_price_data(item["symbol"], bars)
        audits[item["symbol"]] = audit
        if audit["status"] == "no_flags":
            histories[item["symbol"]] = bars
        print(f"M3.10 {'INCLUDE' if audit['status']=='no_flags' else 'QUARANTINE'} {item['symbol']}: {len(bars)} bars; {audit['status']}")
    return histories, audits


def main() -> int:
    histories, audits = load_clean_histories()
    if len(histories) < 3:
        raise RuntimeError(f"Only {len(histories)} clean histories; need at least 3")
    result = run_experiment(histories)
    report = {"run_date": date.today().isoformat(), "source": "public MOEX ISS daily candles",
        "research_only": True, "read_only": True, "execution_enabled": False,
        "strategy": "Donchian20 signal engine; per-trade exit comparison",
        "method": {
            "oos_split": "Chronological 70% history reserved before 30% OOS; OOS split into three consecutive windows per instrument.",
            "entry_exit_timing": "Signal at close[t]; entry and signal exit at open[t+1]. Stop/target checked on post-entry daily OHLC.",
            "baseline": "No stop/target; exit only on changed Donchian20 signal or OOS window end.",
            "atr_variants": "ATR(14) stop at 1.5x ATR; fixed targets at 1R, 1.5R, 2R, 3R and 5R.",
            "trailing_variant": "Initial stop at 1.5x ATR; then trail best completed daily high/low by 2x ATR; no fixed take-profit. Trail updates use only completed bars.",
            "adaptive_variant": "Stop is farther of 1.5x ATR or 10-bar swing extreme plus/minus 0.25 ATR; target at 2R.",
            "costs": {"fee_bps_per_side": FEE_BPS, "slippage_bps_per_side": SLIPPAGE_BPS,
                      "cost_bps_per_side": COST_BPS_PER_SIDE,
                      "calculation": "cost_bps_per_side applied separately to entry and exit notionals; approx 2x per-side bps for similar entry/exit prices"},
            "same_bar_policy": "If stop and target both touched in one daily bar, stop is assumed first; stop gaps fill at worse opening price.",
            "aggregation": "Pooled trade-level statistics, not an equal-capital portfolio equity curve; no portfolio max drawdown is inferred."
        },
        "data_quality": {"histories_loaded": len(audits), "clean_histories_used": len(histories),
            "quarantined": {s: {"status": a["status"], "event_count": a["event_count"]}
                            for s, a in audits.items() if a["status"] != "no_flags"},
            "used_symbols": sorted(histories),
            "data_range": {"earliest": min(b[0]["date"] for b in histories.values()),
                           "latest": max(b[-1]["date"] for b in histories.values())}},
        "risk_sizing": {"risk_budget_rub_per_trade": RISK_BUDGET_RUB,
            "sizing_formula": "units = risk budget / (stop distance per unit + estimated round-trip costs at stop)",
            "warning": "Fractional theoretical units; lot-size rounding, liquidity and portfolio capital constraints are not modeled."},
        "parameters": {"atr_period": ATR_PERIOD, "stop_atr": STOP_ATR, "reward_multiple": REWARD_R,
                       "swing_lookback": SWING_LOOKBACK, "swing_buffer_atr": SWING_BUFFER_ATR},
        **result,
        "limitations": ["Raw daily prices; corporate actions/dividends are not adjusted or verified.",
            "No intraday ordering beyond conservative stop-first handling when both barriers hit.",
            "No borrow fees, locate availability, forced buy-ins, taxes, financing or market impact.",
            "Pooled per-trade metrics are not a portfolio simulation and do not establish strategy alpha.",
            "M1 sample cap and M2 raw-price quality filters apply; universe is not exhaustive.",
            "Parameter selection bias remains; no candidate is promoted by this experiment."]}
    out = Path("reports")
    out.mkdir(exist_ok=True)
    (out / "m3_10_trade_exit_comparison.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = ["variant", "side", "trade_count", "win_rate_pct", "mean_net_return_pct", "median_net_return_pct",
              "avg_win_pct", "avg_loss_pct", "profit_factor", "expectancy_pct", "mean_realized_r", "mean_realized_pnl_rub", "mean_position_notional_rub", "mean_planned_profit_at_target_rub", "exit_reasons"]
    with (out / "m3_10_trade_exit_summary.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for name, metrics in report["summary"].items():
            pooled = {key: value for key, value in metrics.items() if key != "by_side"}
            pooled["exit_reasons"] = json.dumps(pooled["exit_reasons"], ensure_ascii=False, sort_keys=True)
            writer.writerow({"variant": name, "side": "ALL", **pooled})
            for side, side_metrics in metrics["by_side"].items():
                side_row = dict(side_metrics)
                side_row["exit_reasons"] = json.dumps(side_row["exit_reasons"], ensure_ascii=False, sort_keys=True)
                writer.writerow({"variant": name, "side": side, **side_row})
    journal_fields = ["symbol", "window", "variant", "trade_number", "side", "entry_date", "exit_date", "entry", "stop_price", "target_price", "exit", "risk_per_unit", "planned_reward_per_unit", "planned_rr", "exit_reason", "gross_pnl_per_unit", "net_pnl_per_unit", "net_return_pct", "realized_r", "risk_budget_rub", "theoretical_units", "position_notional_rub", "planned_loss_at_stop_rub_including_costs", "planned_profit_at_target_rub_net_estimate", "realized_pnl_rub"]
    with (out / "m3_10_trade_journal.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=journal_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(report["trade_journal"])
    print("M3.10 SUMMARY:", json.dumps(report["summary"], ensure_ascii=False))
    print(f"M3.10 DATA: {len(histories)} clean / {len(audits)} loaded; {result['window_count']} instrument-windows")
    print("M3.10 RESULT: PASS — per-trade exit comparison completed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"M3.10 FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
