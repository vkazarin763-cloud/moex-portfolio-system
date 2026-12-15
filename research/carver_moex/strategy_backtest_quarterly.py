"""Roll-aware, causal daily-bar backtest for quarterly MOEX Si futures.

Research only. Signals use a forward-adjusted series whose roll offsets become
known on each roll date. P/L is calculated on the actual held contract, never
across the price gap between expiries. Roll execution costs model closing the
outgoing contract and opening the incoming contract.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from datetime import date
from pathlib import Path

from research.carver_moex.roll_audit import audit_roll_calendar

FINAM_FUTURES_BUY_RATE = 0.0
FINAM_FUTURES_SELL_RATE = 0.0008
SI_TICK_VALUE_RUB = 1.0


def _date(value):
    return date.fromisoformat(str(value)[:10])


def build_causal_series(payload: dict, roll_audit: dict) -> dict:
    """Build a causal adjusted signal series and actual-contract execution map."""
    contracts = sorted(payload.get("contracts", []), key=lambda x: _date(x["expiry_date"]))
    daily_bars = payload.get("daily_bars", {})
    roll_pairs = roll_audit.get("roll_pairs", [])
    if len(contracts) < 2 or len(roll_pairs) != len(contracts) - 1:
        raise ValueError("one audited roll is required for every adjacent contract pair")

    indexes = {}
    for contract in contracts:
        secid = contract["secid"]
        rows = daily_bars.get(secid, [])
        idx = {}
        for row in rows:
            day = _date(row["begin"])
            if day in idx:
                raise ValueError(f"duplicate daily candle for {secid} on {day}")
            idx[day] = row
        indexes[secid] = idx

    roll_by_day = {}
    for i, pair in enumerate(roll_pairs):
        if pair.get("outgoing_secid") != contracts[i]["secid"] or pair.get("incoming_secid") != contracts[i + 1]["secid"]:
            raise ValueError("roll pair order does not match verified contract order")
        day = _date(pair["proposed_roll_date"])
        if day in roll_by_day:
            raise ValueError("duplicate roll date")
        if day not in indexes[pair["outgoing_secid"]] or day not in indexes[pair["incoming_secid"]]:
            raise ValueError(f"both contracts need candles on roll date {day}")
        roll_by_day[day] = pair

    # Hold the outgoing contract through the roll-date close. The incoming
    # contract becomes active immediately after that close.
    active_during_day = {}
    for i, contract in enumerate(contracts):
        secid = contract["secid"]
        previous_roll = _date(roll_pairs[i - 1]["proposed_roll_date"]) if i else None
        next_roll = _date(roll_pairs[i]["proposed_roll_date"]) if i < len(roll_pairs) else None
        for day in indexes[secid]:
            if previous_roll and day <= previous_roll:
                continue
            if next_roll and day > next_roll:
                continue
            active_during_day[day] = secid
    dates = sorted(active_during_day)
    if len(dates) < 100:
        raise ValueError("at least 100 stitched trading sessions are required")
    if len(set(dates)) != len(dates):
        raise ValueError("stitched dates must be unique")

    rows = []
    offset = 0.0
    for day in dates:
        during = active_during_day[day]
        raw_close = float(indexes[during][day]["close"])
        adjusted_close = raw_close + offset
        roll = roll_by_day.get(day)
        after = during
        offset_after_close = offset
        if roll:
            after = roll["incoming_secid"]
            incoming_close = float(indexes[after][day]["close"])
            offset_after_close = adjusted_close - incoming_close
            if not math.isclose(adjusted_close, incoming_close + offset_after_close, abs_tol=1e-8):
                raise ValueError("causal roll adjustment continuity check failed")
            offset = offset_after_close
        rows.append({
            "date": day.isoformat(),
            "contract_during_day": during,
            "active_after_close": after,
            "raw_close": raw_close,
            "adjusted_close": adjusted_close,
            "adjustment_after_close": offset_after_close,
            "is_roll_date": bool(roll),
            "roll": roll,
        })

    return {
        "dates": dates,
        "rows": rows,
        "indexes": indexes,
        "roll_by_day": roll_by_day,
        "roll_count": len(roll_by_day),
        "first_date": dates[0].isoformat(),
        "last_date": dates[-1].isoformat(),
    }


def make_signals(rows: list[dict]) -> dict[str, list[int]]:
    closes = [float(row["adjusted_close"]) for row in rows]
    signals = {"trend_20": [0] * len(rows), "trend_60": [0] * len(rows)}
    for i, close in enumerate(closes):
        if i >= 20:
            signals["trend_20"][i] = (close > closes[i - 20]) - (close < closes[i - 20])
        if i >= 60:
            signals["trend_60"][i] = (close > closes[i - 60]) - (close < closes[i - 60])
    return signals


def _sell_fee(raw_price: float, units: int, rate: float) -> float:
    # MOEX Si is quoted in RUB per 1,000 USD contract lot.
    return raw_price * units * rate


def _execution_cost(old_position: int, new_position: int, row: dict,
                    indexes: dict, day: date, ticks_per_side: float,
                    sell_rate: float) -> tuple[float, float, int]:
    """Return commission, tick cost and execution count at today's close."""
    if row["is_roll_date"]:
        roll = row["roll"]
        outgoing = roll["outgoing_secid"]
        incoming = roll["incoming_secid"]
        outgoing_close = float(indexes[outgoing][day]["close"])
        incoming_close = float(indexes[incoming][day]["close"])
        orders = abs(old_position) + abs(new_position)
        commission = (
            _sell_fee(outgoing_close, max(old_position, 0), sell_rate)
            + _sell_fee(incoming_close, max(-new_position, 0), sell_rate)
        )
    else:
        secid = row["contract_during_day"]
        close = float(indexes[secid][day]["close"])
        orders = abs(new_position - old_position)
        commission = _sell_fee(close, max(old_position - new_position, 0), sell_rate)
    return commission, orders * ticks_per_side * SI_TICK_VALUE_RUB, orders


def _simulate(series: dict, signal: list[int], ticks_per_side: float,
              start_index: int, sell_rate: float) -> dict:
    rows, dates, indexes = series["rows"], series["dates"], series["indexes"]
    if start_index < 0 or start_index >= len(rows) - 1:
        raise ValueError("invalid backtest start index")
    old_position = signal[start_index - 1] if start_index > 0 else 0
    gross_values, commission_values, tick_values, net_values = [], [], [], []
    equity = [0.0]
    roll_events = 0
    execution_count = 0

    for i in range(start_index, len(rows) - 1):
        day = dates[i]
        next_day = dates[i + 1]
        row = rows[i]
        new_position = signal[i]
        commission, tick_cost, orders = _execution_cost(
            old_position, new_position, row, indexes, day, ticks_per_side, sell_rate
        )
        active_contract = row["active_after_close"]
        price_now = float(indexes[active_contract][day]["close"])
        price_next = float(indexes[active_contract][next_day]["close"])
        pnl = new_position * (price_next - price_now)
        net = pnl - commission - tick_cost
        gross_values.append(pnl)
        commission_values.append(commission)
        tick_values.append(tick_cost)
        net_values.append(net)
        equity.append(equity[-1] + net)
        execution_count += orders
        if row["is_roll_date"] and orders:
            roll_events += 1
        old_position = new_position

    # Liquidate the final position at the last available close.
    final_row, final_day = rows[-1], dates[-1]
    final_position = old_position
    final_sec = final_row["active_after_close"]
    final_close = float(indexes[final_sec][final_day]["close"])
    final_orders = abs(final_position)
    final_fee = _sell_fee(final_close, max(final_position, 0), sell_rate)
    final_tick = final_orders * ticks_per_side * SI_TICK_VALUE_RUB
    if net_values:
        commission_values[-1] += final_fee
        tick_values[-1] += final_tick
        net_values[-1] -= final_fee + final_tick
        equity[-1] -= final_fee + final_tick
    execution_count += final_orders

    peak = max_drawdown = 0.0
    for value in equity:
        peak = max(peak, value)
        max_drawdown = max(max_drawdown, peak - value)
    daily_std = statistics.stdev(net_values) if len(net_values) > 1 else 0.0
    mean_net = statistics.mean(net_values) if net_values else 0.0
    return {
        "gross_pnl_rub_per_contract": round(sum(gross_values), 2),
        "estimated_finam_sell_commission_rub_per_contract": round(sum(commission_values), 2),
        "estimated_tick_cost_rub_per_contract": round(sum(tick_values), 2),
        "estimated_total_cost_rub_per_contract": round(sum(commission_values) + sum(tick_values), 2),
        "net_pnl_rub_per_contract": round(sum(net_values), 2),
        "max_drawdown_rub_per_contract": round(max_drawdown, 2),
        "annualized_daily_sharpe": round(mean_net / daily_std * math.sqrt(252), 3) if daily_std else 0.0,
        "win_days_pct": round(100 * sum(value > 0 for value in net_values) / len(net_values), 2) if net_values else 0.0,
        "active_days": sum(position != 0 for position in signal[start_index:]),
        "execution_count_including_rolls_and_final_exit": execution_count,
        "roll_events_with_open_position": roll_events,
        "trading_days": len(net_values),
        "sample_from": dates[start_index + 1].isoformat(),
        "sample_to": dates[-1].isoformat(),
    }


def run_backtest(payload: dict, tick_scenarios=(0.5, 1.0, 2.0),
                 roll_buffer_scenarios=(5, 7, 10), sell_rate=FINAM_FUTURES_SELL_RATE) -> dict:
    if not 0 <= sell_rate < 1:
        raise ValueError("sell commission rate must be between 0 and 1")
    results = []
    roll_summaries = []
    for buffer_days in roll_buffer_scenarios:
        audit = audit_roll_calendar(payload, expiry_buffer_days=buffer_days)
        series = build_causal_series(payload, audit)
        signals = make_signals(series["rows"])
        oos_start = max(61, int(len(series["rows"]) * 0.60))
        # Include the session immediately before the OOS start so its close-to-close
        # P/L and close-time transaction/roll costs are attributed consistently.
        oos_simulation_start = max(0, oos_start - 1)
        roll_summaries.append({
            "expiry_buffer_calendar_days": buffer_days,
            "rolls": [{
                "outgoing": item["outgoing_secid"],
                "incoming": item["incoming_secid"],
                "roll_date": item["proposed_roll_date"],
                "volume_crossover": item["volume_crossover_candidate"],
                "roll_rule": item["roll_rule"],
                "same_day_contract_price_gap_points": round(item["same_day_price_gap"]["absolute"], 2) if item.get("same_day_price_gap") else None,
            } for item in audit["roll_pairs"]],
        })
        for strategy, signal in signals.items():
            for ticks in tick_scenarios:
                full = _simulate(series, signal, float(ticks), 0, sell_rate)
                oos = _simulate(series, signal, float(ticks), oos_simulation_start, sell_rate)
                results.append({"expiry_buffer_calendar_days": buffer_days, "strategy": strategy, "sample": "full", "ticks_per_side": ticks, **full})
                results.append({"expiry_buffer_calendar_days": buffer_days, "strategy": strategy, "sample": "out_of_sample_last_40pct", "ticks_per_side": ticks, **oos})
    return {
        "schema_version": 1,
        "status": "preliminary_roll_aware_research_only",
        "source": "MOEX ISS daily candles for actual quarterly Si contracts",
        "contract": {"family": "Si", "contract_size_usd": 1000, "tick_value_rub": SI_TICK_VALUE_RUB},
        "period": {"from": series["first_date"], "to": series["last_date"]},
        "bars": len(series["rows"]),
        "oos_start": series["dates"][max(61, int(len(series["rows"]) * 0.60))].isoformat(),
        "execution_model": "Signals at close; next-session holding; one contract; P/L only on the actual held contract; roll closes outgoing and opens incoming at the roll-date close; final liquidation included.",
        "cost_model": {
            "finam_buy_rate": FINAM_FUTURES_BUY_RATE,
            "finam_sell_rate": sell_rate,
            "finam_sell_fee_basis": "raw Si close in RUB per 1,000 USD lot; no extra x1000 multiplier",
            "tick_cost_scenarios_per_execution_side": list(tick_scenarios),
            "roll_execution_cost": "two legs when position is maintained across a roll; one or zero legs when position is reduced or flat",
            "roll_price_gap_treatment": "reported as term-structure diagnostic, not booked as a transaction loss",
            "spread_slippage": "not present in daily OHLCV; tick scenarios are proxies, not observed fills",
        },
        "roll_scenarios": roll_summaries,
        "results": results,
        "limitations": [
            "Trend 20 and Trend 60 are simple independent research proxies, not a reproduction of Robert Carver's proprietary rules.",
            "Roll dates use expiry-buffer fallback because no eligible two-session incoming-volume crossover was detected in the supplied overlaps.",
            "Roll-date execution prices are daily closes, not executable bid/ask quotes.",
            "No exchange fee, margin financing, taxes, market impact or intraday slippage is included.",
            "Only 648 daily sessions from 2023-09-01 through 2026-03-19 are available.",
            "One-contract RUB P/L is not account return and does not model capital or margin requirements.",
            "No profitability claim; all strategy parameters are fixed and not optimized.",
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="carver-si-2023-2026-raw.json")
    parser.add_argument("--output", default="carver-si-quarterly-roll-aware-backtest.json")
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = run_backtest(payload)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"period": report["period"], "oos_start": report["oos_start"],
                      "roll_scenarios": report["roll_scenarios"], "results": report["results"]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
