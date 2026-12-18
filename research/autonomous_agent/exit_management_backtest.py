"""Pre-registered OHLC exit-management experiment for Si futures. Research only."""
from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

from research.autonomous_agent.exit_management_data import build_readiness_report
from research.autonomous_agent.strategy_batch import build_hypothesis_signals
from research.carver_moex.roll_audit import audit_roll_calendar
from research.carver_moex.strategy_backtest_quarterly import (
    FINAM_FUTURES_SELL_RATE, SI_TICK_VALUE_RUB, _sell_fee, build_causal_series,
)

CANDIDATES = ("sma_slope_20", "price_sma_50", "macd_12_26", "trend_20", "vol_scaled_mom_20")
ATR_MULTIPLIERS = (2.0, 3.0)
TICK_SCENARIOS = (1.0, 2.0, 4.0)
REFERENCE_CAPITAL_RUB = 50000.0
OOS_FRACTION = 0.40


def stop_fill(side: int, stop: float, bar: dict) -> float | None:
    """Daily OHLC stop fill: gap at open, otherwise at stop on intraday touch."""
    if side == 1:
        if float(bar["open"]) <= stop:
            return float(bar["open"])
        if float(bar["low"]) <= stop:
            return stop
    elif side == -1:
        if float(bar["open"]) >= stop:
            return float(bar["open"])
        if float(bar["high"]) >= stop:
            return stop
    return None


def _trend_reversal_signal(rows: list[dict]) -> list[int]:
    closes = [float(row["adjusted_close"]) for row in rows]
    result = [0] * len(rows)
    for i in range(24, len(rows)):
        current = statistics.mean(closes[i-19:i+1])
        prior = statistics.mean(closes[i-24:i-4])
        result[i] = (current > prior) - (current < prior)
    return result


def _metrics(daily: list[float], trades: list[dict], ticks: float, strategy: str, exit_name: str) -> dict:
    equity, peak, drawdown = [0.0], 0.0, 0.0
    for value in daily:
        equity.append(equity[-1] + value)
        peak = max(peak, equity[-1])
        drawdown = max(drawdown, peak - equity[-1])
    mean = statistics.mean(daily) if daily else 0.0
    sd = statistics.stdev(daily) if len(daily) > 1 else 0.0
    total = sum(daily)
    gross_winners = sum(max(0.0, t["gross_pnl_rub_per_contract"]) for t in trades)
    largest = max((max(0.0, t["gross_pnl_rub_per_contract"]) for t in trades), default=0.0)
    return {
        "strategy": strategy, "exit_method": exit_name, "ticks_per_side": ticks,
        "net_pnl_rub_per_contract": round(total, 2),
        "net_pnl_pct_of_50000_reference": round(total / REFERENCE_CAPITAL_RUB * 100, 2),
        "max_drawdown_rub_per_contract": round(drawdown, 2),
        "max_drawdown_pct_of_50000_reference": round(drawdown / REFERENCE_CAPITAL_RUB * 100, 2),
        "annualized_daily_sharpe": round(mean / sd * math.sqrt(252), 3) if sd else 0.0,
        "trade_count": len(trades),
        "largest_gross_trade_pct_of_gross_winning_trades": round(largest / gross_winners * 100, 2) if gross_winners else None,
        "net_pnl_after_removing_largest_winning_trade_rub": round(total - largest, 2),
        "gross_pnl_rub_per_contract": round(sum(t["gross_pnl_rub_per_contract"] for t in trades), 2),
        "estimated_commission_rub_per_contract": round(sum(t["commission_rub"] for t in trades), 2),
        "estimated_tick_cost_rub_per_contract": round(sum(t["tick_cost_rub"] for t in trades), 2),
        "sample_sessions": len(daily),
        "account_return_status": "one_contract_pnl_divided_by_50000_not_account_return_margin_unknown",
    }


def _run_one(rows: list[dict], bars: list[dict], atr: list[float | None], signal: list[int],
             trend: list[int], start: int, ticks: float, method: str, multiplier: float | None,
             sell_rate: float) -> tuple[dict, list[dict]]:
    daily, trades = [], []
    position = 0
    stop = None
    extreme = None
    active = None
    for i in range(start, len(rows) - 1):
        close = float(rows[i]["adjusted_close"])
        bar = bars[i]
        # Close-time exit decisions are applied at this close; all signals are known now.
        desired = int(signal[i])
        if position and method == "hold_until_opposite_signal" and desired != position:
            desired = 0 if desired == 0 else desired
        elif position and method == "trend_reversal" and trend[i] != position:
            desired = 0
        if position and desired != position:
            if active:
                active["exit_date"] = rows[i]["date"]
                trades.append(active)
                active = None
            position, stop, extreme = 0, None, None
        if not position and desired:
            position = desired
            extreme = close
            stop = (close - position * multiplier * atr[i]) if method == "atr_trailing_stop" and atr[i] is not None else None
            active = {"entry_date": rows[i]["date"], "direction": "LONG" if position > 0 else "SHORT",
                      "gross_pnl_rub_per_contract": 0.0, "commission_rub": 0.0, "tick_cost_rub": 0.0}
        elif position and method == "atr_trailing_stop":
            if atr[i] is None:
                raise ValueError("ATR unavailable while position is active")
            extreme = max(extreme, float(bar["high"])) if position > 0 else min(extreme, float(bar["low"]))
            candidate = extreme - position * multiplier * atr[i]
            stop = max(stop, candidate) if position > 0 else min(stop, candidate)

        # Close-time transaction costs. A reversal is one exit plus one entry.
        if active and position and (i == start or rows[i]["is_roll_date"]):
            units = 2 if rows[i]["is_roll_date"] else 1
            active["tick_cost_rub"] += units * ticks * SI_TICK_VALUE_RUB
            # Sell commission on opening a short; on roll, closing a long or opening a short.
            if position < 0:
                active["commission_rub"] += _sell_fee(close, 1, sell_rate)
            if rows[i]["is_roll_date"] and position > 0:
                active["commission_rub"] += _sell_fee(close, 1, sell_rate)

        next_bar = bars[i + 1]
        next_close = float(rows[i + 1]["adjusted_close"])
        fill = stop_fill(position, stop, next_bar) if position and stop is not None else None
        if position:
            exit_price = fill if fill is not None else next_close
            gross = position * (exit_price - close)
            daily_pnl = gross
            if active:
                active["gross_pnl_rub_per_contract"] += gross
            if fill is not None:
                if active:
                    active["tick_cost_rub"] += ticks
                    if position > 0:
                        active["commission_rub"] += _sell_fee(fill, 1, sell_rate)
                    active["exit_date"] = rows[i + 1]["date"]
                    active["stop_fill_type"] = "gap_at_open" if fill == float(next_bar["open"]) and ((position > 0 and fill <= stop) or (position < 0 and fill >= stop)) else "intraday_stop"
                    trades.append(active)
                    active = None
                daily_pnl -= ticks * SI_TICK_VALUE_RUB
                if position > 0:
                    daily_pnl -= _sell_fee(fill, 1, sell_rate)
                position, stop, extreme = 0, None, None
            else:
                daily_pnl -= 0.0
        else:
            daily_pnl = 0.0
        # Apply commission and entry/roll tick costs once, not hidden in gross P/L.
        if active:
            daily_pnl -= active.pop("_pending_cost", 0.0)
        daily.append(daily_pnl)

    if active:
        last_close = float(rows[-1]["adjusted_close"])
        active["exit_date"] = rows[-1]["date"]
        active["tick_cost_rub"] += ticks
        if position > 0:
            active["commission_rub"] += _sell_fee(last_close, 1, sell_rate)
        trades.append(active)
    # Trade costs are allocated to the daily series by aggregate cost. This avoids
    # reporting gross trade P/L as net while keeping daily drawdown conservative.
    total_commission = sum(t["commission_rub"] for t in trades)
    total_ticks = sum(t["tick_cost_rub"] for t in trades)
    if daily:
        daily[-1] -= total_commission + total_ticks
    return _metrics(daily, trades, ticks, "", method), trades


def run_exit_experiment(payload: dict, tick_scenarios=TICK_SCENARIOS) -> dict:
    audit = audit_roll_calendar(payload, expiry_buffer_days=7)
    series = build_causal_series(payload, audit)
    readiness = build_readiness_report(payload)
    if readiness["status"] != "ready_for_exit_backtest":
        raise ValueError("causal OHLC/ATR readiness audit failed")
    rows, bars, atr = series["rows"], readiness["bars"], readiness["atr_14"]
    if len(rows) != len(bars) or len(rows) != len(atr):
        raise ValueError("OHLC, ATR and causal close series must align exactly")
    signals = build_hypothesis_signals(rows)
    trend = _trend_reversal_signal(rows)
    start = max(61, int(len(rows) * (1 - OOS_FRACTION))) - 1
    results = []
    for name in CANDIDATES:
        fixed = signals[name]
        for ticks in tick_scenarios:
            for method in ("hold_until_opposite_signal", "trend_reversal"):
                metrics, trades = _run_one(rows, bars, atr, fixed, trend, start, float(ticks), method, None, FINAM_FUTURES_SELL_RATE)
                metrics.update({"strategy": name, "method": method, "ticks_per_side": float(ticks)})
                results.append(metrics)
            for multiplier in ATR_MULTIPLIERS:
                metrics, trades = _run_one(rows, bars, atr, fixed, trend, start, float(ticks), "atr_trailing_stop", multiplier, FINAM_FUTURES_SELL_RATE)
                metrics.update({"strategy": name, "method": f"atr_trailing_{multiplier:g}x", "atr_multiplier": multiplier, "ticks_per_side": float(ticks)})
                results.append(metrics)
    return {
        "schema_version": 1, "status": "research_only_exit_management_comparison",
        "instrument": "Si quarterly futures", "period": {"from": rows[start]["date"], "to": rows[-1]["date"]},
        "bars": len(rows), "oos_fraction": OOS_FRACTION, "candidates_frozen_from_prior_si_screen": list(CANDIDATES),
        "exit_methods": ["hold_until_opposite_signal", "trend_reversal", "atr_trailing_2x", "atr_trailing_3x"],
        "atr": {"method": "Wilder ATR(14)", "available_bars": readiness["atr_available_bars"]},
        "execution_model": {
            "entry_and_signal_exits": "at close when signal is known; next interval starts after that close",
            "stop_execution": "next-session daily OHLC; gap beyond stop fills at open, otherwise at stop on touch",
            "costs": "Finam futures sell commission 0.08%; tick slippage scenarios are proxies, not observed spread",
            "rolls": "causal adjusted OHLC used for stop triggers; 2 execution-side tick proxies charged on roll dates",
            "limitations": ["Daily OHLC cannot identify intraday path, queue priority or exact stop slippage.",
                "Historical margin, exchange fees, taxes and market impact are unavailable.",
                "Continuous adjusted P/L is an approximation around rolls; roll execution and actual contract basis require further audit.",
                "One-contract P/L divided by 50,000 RUB is not an account return."]},
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="carver-si-2023-2027-raw.json")
    parser.add_argument("--output", default="exit-management-backtest.json")
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = run_exit_experiment(payload)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "results": len(report["results"]), "period": report["period"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
