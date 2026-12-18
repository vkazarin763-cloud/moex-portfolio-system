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
from research.carver_moex.strategy_backtest_quarterly import FINAM_FUTURES_SELL_RATE, SI_TICK_VALUE_RUB as tick_value_si, _sell_fee, build_causal_series

CANDIDATES = ("sma_slope_20", "price_sma_50", "macd_12_26", "trend_20", "vol_scaled_mom_20")
ATR_MULTIPLIERS = (2.0, 3.0)
TICK_SCENARIOS = (1.0, 2.0, 4.0)
CAPITAL = 50000.0
OOS_FRACTION = 0.40


def stop_fill(side: int, stop: float, bar: dict) -> tuple[float, str] | None:
    """Gap beyond stop fills at open; otherwise a touched stop fills at stop."""
    if side == 1:
        if float(bar["open"]) <= stop:
            return float(bar["open"]), "gap_at_open"
        if float(bar["low"]) <= stop:
            return stop, "intraday_stop"
    elif side == -1:
        if float(bar["open"]) >= stop:
            return float(bar["open"]), "gap_at_open"
        if float(bar["high"]) >= stop:
            return stop, "intraday_stop"
    return None


def _trend_signal(rows: list[dict]) -> list[int]:
    closes = [float(r["adjusted_close"]) for r in rows]
    out = [0] * len(rows)
    for i in range(24, len(rows)):
        a, b = statistics.mean(closes[i-19:i+1]), statistics.mean(closes[i-24:i-4])
        out[i] = (a > b) - (a < b)
    return out


def _simulate(rows, bars, atr, signal, trend, start, ticks, method, multiplier, tick_value):
    daily, trades = [], []
    total_commission = total_ticks = 0.0
    pos, stop, extreme, active = 0, None, None, None
    blocked, previous_signal = False, 0
    for i in range(start, len(rows)-1):
        close = float(rows[i]["adjusted_close"])
        raw_signal = int(signal[i])
        if not pos and method in ("trend_reversal", "atr_trailing_stop") and raw_signal != previous_signal:
            blocked = False
        entered_this_close = False
        if method == "hold_until_opposite_signal":
            desired = -pos if pos and raw_signal == -pos else (raw_signal if not pos and raw_signal else pos)
        elif method == "trend_reversal":
            if pos and trend[i] != pos:
                desired = 0
                blocked = True
            else:
                desired = raw_signal if not pos and raw_signal and not blocked else (pos if pos else 0)
        else:
            if pos:
                desired = raw_signal if raw_signal == -pos else pos
            else:
                desired = raw_signal if raw_signal and not blocked else 0

        day_cost = 0.0
        if desired != pos:
            if pos and active:
                active["exit_date"] = rows[i]["date"]
                trades.append(active)
                active = None
            # Close old and/or open new. Each sell-side unit incurs the broker fee.
            units = abs(desired-pos)
            transaction_ticks = units * ticks * tick_value
            day_cost += transaction_ticks
            total_ticks += transaction_ticks
            sell_units = max(pos-desired, 0)
            if sell_units:
                fee = _sell_fee(close, sell_units, FINAM_FUTURES_SELL_RATE)
                day_cost += fee
                total_commission += fee
            if desired:
                active = {"entry_date": rows[i]["date"], "direction": "LONG" if desired > 0 else "SHORT",
                          "gross_pnl_rub_per_contract": 0.0, "commission_rub": 0.0, "tick_cost_rub": 0.0,
                          "stop_fill_types": []}
            if pos and active is None:
                # Exit costs are included in the daily account curve below.
                pass
            pos, stop, extreme = desired, None, None
            if pos:
                entered_this_close = True
                extreme = close
                if method == "atr_trailing_stop":
                    if atr[i] is None:
                        raise ValueError("ATR unavailable at a signal entry")
                    stop = close - pos * multiplier * atr[i]

        # A roll closes and reopens the same directional exposure at the roll close.
        if pos and rows[i]["is_roll_date"]:
            roll_ticks = 2 * ticks * tick_value
            day_cost += roll_ticks
            total_ticks += roll_ticks
            fee = _sell_fee(close, 1, FINAM_FUTURES_SELL_RATE)
            day_cost += fee
            total_commission += fee
            if active:
                active["tick_cost_rub"] += roll_ticks
                active["commission_rub"] += fee

        if pos and method == "atr_trailing_stop" and not entered_this_close:
            if atr[i] is None:
                raise ValueError("ATR unavailable while position is active")
            extreme = max(extreme, float(bars[i]["high"])) if pos > 0 else min(extreme, float(bars[i]["low"]))
            candidate = extreme - pos * multiplier * atr[i]
            stop = max(stop, candidate) if pos > 0 else min(stop, candidate)

        next_bar = bars[i+1]
        next_close = float(rows[i+1]["adjusted_close"])
        hit = stop_fill(pos, stop, next_bar) if pos and stop is not None else None
        fill, fill_type = hit if hit else (next_close, None)
        gross = pos * (fill-close) if pos else 0.0
        if active:
            active["gross_pnl_rub_per_contract"] += gross
        if hit:
            exit_ticks = ticks * tick_value
            exit_fee = _sell_fee(fill, 1, FINAM_FUTURES_SELL_RATE) if pos > 0 else 0.0
            exit_cost = exit_ticks + exit_fee
            total_ticks += exit_ticks
            total_commission += exit_fee
            day_cost += exit_cost
            if active:
                active["tick_cost_rub"] += ticks * tick_value
                if pos > 0:
                    active["commission_rub"] += _sell_fee(fill, 1, FINAM_FUTURES_SELL_RATE)
                active["exit_date"] = rows[i+1]["date"]
                active["stop_fill_types"].append(fill_type)
                trades.append(active)
                active = None
            if method == "atr_trailing_stop":
                blocked = True
            pos, stop, extreme = 0, None, None
        daily.append(gross-day_cost)
        previous_signal = raw_signal

    # Final close liquidation and costs.
    if pos:
        last = float(rows[-1]["adjusted_close"])
        final_cost = ticks * tick_value
        total_ticks += ticks * tick_value
        if pos > 0:
            final_fee = _sell_fee(last, 1, FINAM_FUTURES_SELL_RATE)
            final_cost += final_fee
            total_commission += final_fee
        if daily:
            daily[-1] -= final_cost
        if active:
            active["tick_cost_rub"] += ticks * tick_value
            if pos > 0:
                active["commission_rub"] += _sell_fee(last, 1, FINAM_FUTURES_SELL_RATE)
            active["exit_date"] = rows[-1]["date"]
            trades.append(active)

    equity, peak, dd = [0.0], 0.0, 0.0
    for value in daily:
        equity.append(equity[-1]+value)
        peak = max(peak, equity[-1])
        dd = max(dd, peak-equity[-1])
    total = sum(daily)
    mean = statistics.mean(daily) if daily else 0.0
    sd = statistics.stdev(daily) if len(daily)>1 else 0.0
    gross_winners = sum(max(0.0,t["gross_pnl_rub_per_contract"]) for t in trades)
    largest = max((max(0.0,t["gross_pnl_rub_per_contract"]) for t in trades), default=0.0)
    return {
        "net_pnl_rub_per_contract": round(total,2),
        "net_pnl_pct_of_50000_reference": round(total/CAPITAL*100,2),
        "max_drawdown_rub_per_contract": round(dd,2),
        "max_drawdown_pct_of_50000_reference": round(dd/CAPITAL*100,2),
        "annualized_daily_sharpe": round(mean/sd*math.sqrt(252),3) if sd else 0.0,
        "trade_count": len(trades),
        "largest_gross_trade_pct_of_gross_winning_trades": round(largest/gross_winners*100,2) if gross_winners else None,
        "net_pnl_after_removing_largest_winning_trade_rub": round(total-largest,2),
        "gross_pnl_rub_per_contract": round(sum(t["gross_pnl_rub_per_contract"] for t in trades),2),
        "estimated_commission_rub_per_contract": round(total_commission,2),
        "estimated_tick_cost_rub_per_contract": round(total_ticks,2),
        "sample_sessions": len(daily),
        "daily_pnl_rub_per_contract": [round(value, 8) for value in daily],
        "account_return_status": "one_contract_pnl_divided_by_50000_not_account_return_margin_unknown",
        "trade_log": trades,
    }


def instrument_settings(instrument: str) -> tuple[str, float]:
    settings = {"si": ("Si quarterly futures", tick_value_si), "mix": ("MIX index futures", 25.0), "sberf": ("SBRF Sberbank futures", 1.0)}
    if instrument not in settings:
        raise ValueError(f"unsupported instrument: {instrument}")
    return settings[instrument]


def run_exit_experiment(payload: dict, tick_scenarios=TICK_SCENARIOS, instrument: str = "si") -> dict:
    instrument_label, tick_value = instrument_settings(instrument)
    audit = audit_roll_calendar(payload, expiry_buffer_days=7)
    series = build_causal_series(payload, audit)
    readiness = build_readiness_report(payload)
    if readiness["status"] != "ready_for_exit_backtest":
        raise ValueError("causal OHLC/ATR readiness audit failed")
    rows, bars, atr = series["rows"], readiness["bars"], readiness["atr_14"]
    if not (len(rows)==len(bars)==len(atr)):
        raise ValueError("OHLC, ATR and causal close series are misaligned")
    signals = build_hypothesis_signals(rows)
    trend = _trend_signal(rows)
    start = max(61, int(len(rows)*(1-OOS_FRACTION)))-1
    results = []
    for name in CANDIDATES:
        for ticks in tick_scenarios:
            configs = [("hold_until_opposite_signal",None),("trend_reversal",None)]
            configs += [("atr_trailing_stop",k) for k in (2.0,3.0)]
            for method, multiplier in configs:
                result = _simulate(rows,bars,atr,signals[name],trend,start,float(ticks),method,multiplier,tick_value)
                trades = result.pop("trade_log")
                result.pop("daily_pnl_rub_per_contract")
                results.append({"strategy":name,"method":method if multiplier is None else f"atr_trailing_{multiplier:g}x",
                                "atr_multiplier":multiplier,"ticks_per_side":float(ticks),**result})
    return {
        "schema_version":1,"status":"research_only_exit_management_comparison",
        "instrument":instrument_label,"tick_value_rub":tick_value,"period":{"from":rows[start]["date"],"to":rows[-1]["date"]},
        "bars":len(rows),"oos_fraction":OOS_FRACTION,"candidates_frozen_from_prior_si_screen":list(CANDIDATES),
        "exit_methods":["hold_until_opposite_signal","trend_reversal","atr_trailing_2x","atr_trailing_3x"],
        "atr":{"method":"Wilder ATR(14)","available_bars":readiness["atr_available_bars"]},
        "execution_model":{
            "entries_and_signal_exits":"at close using information available at that close",
            "stops":"next-session OHLC; gap beyond stop fills at open, otherwise at stop on touch",
            "costs":"Finam futures sell commission 0.08%; 1/2/4 tick scenarios are slippage proxies",
            "rolls":"two tick-side proxies and one sell-side commission per held contract at roll close",
            "limitations":["Daily OHLC cannot identify intraday path, queue priority or exact stop slippage.",
              "Historical margin, exchange fees, taxes and market impact are unavailable.",
              "Continuous causal adjusted price changes approximate contract P/L; roll execution needs a separate actual-contract audit.",
              "One-contract P/L divided by 50,000 RUB is not an account return."]},
        "results":results,
    }


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--input",default="carver-si-2023-2027-raw.json")
    parser.add_argument("--instrument", choices=("si", "mix", "sberf"), default="si")
    parser.add_argument("--output",default="exit-management-backtest.json")
    args=parser.parse_args()
    payload=json.loads(Path(args.input).read_text(encoding="utf-8"))
    report=run_exit_experiment(payload, instrument=args.instrument)
    Path(args.output).write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":report["status"],"results":len(report["results"]),"period":report["period"]}))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
