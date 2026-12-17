"""Causal OHLC alignment and ATR readiness audit for roll-aware MOEX research.

No signals, P/L, orders, or trading actions are produced here.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from research.carver_moex.roll_audit import audit_roll_calendar
from research.carver_moex.strategy_backtest_quarterly import build_causal_series

ATR_PERIOD = 14


def build_causal_ohlc(payload: dict) -> list[dict]:
    """Align actual-contract OHLC to the causal close-adjusted series.

    The adjustment applied to a session is only the offset known after the
    preceding session's close. On a roll date, OHLC belongs to the outgoing
    contract traded during that day; the new contract is active after its close.
    """
    roll_audit = audit_roll_calendar(payload, expiry_buffer_days=7)
    series = build_causal_series(payload, roll_audit)
    indexes = series["indexes"]
    result = []
    previous_offset = 0.0
    for i, row in enumerate(series["rows"]):
        day = series["dates"][i]
        secid = row["contract_during_day"]
        raw = indexes[secid].get(day)
        if raw is None:
            raise ValueError(f"missing OHLC candle for {secid} on {day}")
        try:
            values = {key: float(raw[key]) for key in ("open", "high", "low", "close")}
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid OHLC values for {secid} on {day}") from exc
        if not all(math.isfinite(value) for value in values.values()):
            raise ValueError(f"non-finite OHLC values for {secid} on {day}")
        if values["low"] > min(values["open"], values["close"]) or values["high"] < max(values["open"], values["close"]) or values["low"] > values["high"]:
            raise ValueError(f"invalid OHLC geometry for {secid} on {day}")
        offset = previous_offset
        result.append({
            "date": day.isoformat(),
            "secid": secid,
            "is_roll_date": bool(row["is_roll_date"]),
            "open": values["open"] + offset,
            "high": values["high"] + offset,
            "low": values["low"] + offset,
            "close": values["close"] + offset,
            "raw_open": values["open"],
            "raw_high": values["high"],
            "raw_low": values["low"],
            "raw_close": values["close"],
            "causal_adjustment_known_before_session": offset,
        })
        previous_offset = float(row["adjustment_after_close"])
    return result


def wilder_atr(bars: list[dict], period: int = ATR_PERIOD) -> list[float | None]:
    """Return causal Wilder ATR; ATR at index i uses OHLC through i only."""
    if period < 1:
        raise ValueError("ATR period must be positive")
    true_ranges = []
    previous_close = None
    for bar in bars:
        high, low, close = (float(bar[k]) for k in ("high", "low", "close"))
        tr = high - low if previous_close is None else max(
            high - low, abs(high - previous_close), abs(low - previous_close)
        )
        true_ranges.append(tr)
        previous_close = close
    result: list[float | None] = [None] * len(bars)
    if len(true_ranges) < period:
        return result
    current = sum(true_ranges[:period]) / period
    result[period - 1] = current
    for i in range(period, len(true_ranges)):
        current = ((period - 1) * current + true_ranges[i]) / period
        result[i] = current
    return result


def build_readiness_report(payload: dict) -> dict:
    bars = build_causal_ohlc(payload)
    atr = wilder_atr(bars)
    available = sum(value is not None for value in atr)
    return {
        "schema_version": 1,
        "status": "ready_for_exit_backtest" if available >= 100 else "insufficient_ohlc_history",
        "source": "MOEX ISS daily OHLC for actual Si futures contracts",
        "bar_count": len(bars),
        "first_date": bars[0]["date"] if bars else None,
        "last_date": bars[-1]["date"] if bars else None,
        "atr_method": "Wilder ATR(14), true range uses current high/low and previous close",
        "atr_available_bars": available,
        "roll_date_bars": sum(bool(bar["is_roll_date"]) for bar in bars),
        "adjustment_policy": "Only roll offsets known at the preceding close are applied to each session's OHLC; roll-date OHLC uses outgoing contract.",
        "lookahead_policy": "ATR at session i uses OHLC no later than session i; it is available only after that session closes.",
        "limitations": [
            "This is a data-alignment/readiness audit, not an exit-strategy backtest.",
            "Daily OHLC cannot determine intraday path or stop execution queue priority.",
            "Stop fills use must be stress-tested for gaps and adverse slippage in the next stage.",
            "Continuous adjusted prices are for signals; P/L must use actual held-contract prices.",
        ],
        "bars": bars,
        "atr_14": atr,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Audited raw Si contract histories")
    parser.add_argument("--output", default="exit-management-data-audit.json")
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = build_readiness_report(payload)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in (
        "status", "bar_count", "first_date", "last_date", "atr_available_bars", "roll_date_bars"
    )}, ensure_ascii=False))
    return 0 if report["status"] == "ready_for_exit_backtest" else 1


if __name__ == "__main__":
    raise SystemExit(main())
