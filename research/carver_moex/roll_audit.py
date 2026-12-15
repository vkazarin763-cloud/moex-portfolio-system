"""Audit adjacent MOEX futures expiries and propose observable roll dates.

This module deliberately does not infer expiry dates from ticker suffixes.
The caller must supply verified expiry dates and per-contract daily OHLCV rows.
It reports overlap, calendar gaps, price differences and a volume-crossover roll
candidate. It does not create an adjusted continuous price series or P/L.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def _day(value: Any) -> date:
    return date.fromisoformat(str(value)[:10])


def audit_expiry_pair(
    outgoing: dict,
    incoming: dict,
    outgoing_bars: list[dict],
    incoming_bars: list[dict],
    *,
    expiry_buffer_days: int = 5,
    volume_crossover_sessions: int = 2,
) -> dict:
    """Compare two adjacent expiries using supplied, explicitly verified metadata."""
    for item in (outgoing, incoming):
        if not item.get("secid") or not item.get("expiry_date"):
            raise ValueError("Each contract needs secid and verified expiry_date")
        _day(item["expiry_date"])
    if _day(outgoing["expiry_date"]) >= _day(incoming["expiry_date"]):
        raise ValueError("outgoing expiry must precede incoming expiry")
    if expiry_buffer_days < 0 or volume_crossover_sessions < 1:
        raise ValueError("invalid roll policy")

    def index(rows: list[dict]) -> dict[date, dict]:
        result = {}
        for row in rows:
            d = _day(row["begin"])
            if d in result:
                raise ValueError(f"duplicate candle date for {d.isoformat()}")
            result[d] = row
        return result

    old = index(outgoing_bars)
    new = index(incoming_bars)
    overlap = sorted(set(old) & set(new))
    old_dates, new_dates = sorted(old), sorted(new)
    old_last = old_dates[-1] if old_dates else None
    new_first = new_dates[0] if new_dates else None

    crossovers = []
    streak = 0
    for d in overlap:
        try:
            old_vol = float(old[d].get("volume") or 0)
            new_vol = float(new[d].get("volume") or 0)
        except (TypeError, ValueError):
            streak = 0
            continue
        if new_vol > old_vol and new_vol > 0:
            streak += 1
            if streak >= volume_crossover_sessions:
                crossovers.append(d)
        else:
            streak = 0
    raw_crossover_date = crossovers[0] if crossovers else None
    expiry_date = _day(outgoing["expiry_date"])
    expiry_fallback = expiry_date - timedelta(days=expiry_buffer_days)

    # A volume crossover on/after the safety cutoff is too late to use as a
    # planned roll. Keep it visible for diagnostics, but fall back to the
    # latest observed overlapping session at least expiry_buffer_days early.
    crossover_date = (
        raw_crossover_date
        if raw_crossover_date is not None and raw_crossover_date <= expiry_fallback
        else None
    )
    late_crossover_date = (
        raw_crossover_date
        if raw_crossover_date is not None and raw_crossover_date > expiry_fallback
        else None
    )
    if crossover_date:
        proposed = crossover_date
        rule = f"incoming volume exceeded outgoing volume for {volume_crossover_sessions} consecutive overlapping sessions before safety cutoff"
    else:
        # Never use a crossover that arrives inside the expiry safety buffer.
        eligible_sessions = [d for d in overlap if d <= expiry_fallback]
        proposed = eligible_sessions[-1] if eligible_sessions else expiry_fallback
        if late_crossover_date:
            rule = (
                "late volume crossover rejected: confirmation occurred inside the "
                "expiry safety buffer; used latest observed overlapping session on or "
                "before verified outgoing expiry minus calendar-day buffer"
            )
        elif eligible_sessions:
            rule = (
                "fallback: latest observed overlapping trading session on or before "
                "verified outgoing expiry minus calendar-day buffer"
            )
        else:
            rule = (
                "fallback: verified outgoing expiry minus calendar-day buffer; "
                "no earlier overlapping session supplied, manual calendar review required"
            )

    price_gap = None
    if proposed in old and proposed in new:
        try:
            old_close = float(old[proposed]["close"])
            new_close = float(new[proposed]["close"])
            if old_close != 0:
                price_gap = {
                    "outgoing_close": old_close,
                    "incoming_close": new_close,
                    "absolute": new_close - old_close,
                    "percent_of_outgoing": (new_close / old_close - 1) * 100,
                }
        except (KeyError, TypeError, ValueError):
            pass

    return {
        "outgoing_secid": outgoing["secid"],
        "outgoing_expiry_date": expiry_date.isoformat(),
        "incoming_secid": incoming["secid"],
        "incoming_expiry_date": _day(incoming["expiry_date"]).isoformat(),
        "outgoing_last_candle": old_last.isoformat() if old_last else None,
        "incoming_first_candle": new_first.isoformat() if new_first else None,
        "overlap_sessions": len(overlap),
        "overlap_start": overlap[0].isoformat() if overlap else None,
        "overlap_end": overlap[-1].isoformat() if overlap else None,
        "calendar_gap_days_between_available_ranges": (
            (new_first - old_last).days - 1 if old_last and new_first and new_first > old_last else 0
        ),
        "volume_crossover_candidate": crossover_date.isoformat() if crossover_date else None,
        "late_volume_crossover_rejected": late_crossover_date.isoformat() if late_crossover_date else None,
        "expiry_buffer_fallback": expiry_fallback.isoformat(),
        "proposed_roll_date": proposed.isoformat(),
        "roll_rule": rule,
        "same_day_price_gap": price_gap,
        "warnings": [
            "Expiry dates must be sourced from official MOEX contract specifications or calendars.",
            "Volume crossover is accepted only before the expiry safety cutoff; late confirmation is rejected.",
            "Volume crossover is only a candidate; validate the trading session calendar and execution costs.",
            "The expiry fallback threshold uses calendar days; when possible, the proposed date is snapped back to an observed overlapping session.",
            "No continuous series or adjusted prices are generated by this audit.",
        ],
    }


def audit_roll_calendar(payload: dict, *, expiry_buffer_days: int = 5,
                        volume_crossover_sessions: int = 2) -> dict:
    contracts = payload.get("contracts", [])
    bars = payload.get("daily_bars", {})
    if not isinstance(contracts, list) or not isinstance(bars, dict):
        raise ValueError("input requires contracts[] and daily_bars{}")
    ordered = sorted(contracts, key=lambda x: _day(x["expiry_date"]))
    if len(ordered) < 2:
        raise ValueError("at least two verified expiries are required")
    results = []
    for outgoing, incoming in zip(ordered, ordered[1:]):
        results.append(audit_expiry_pair(
            outgoing, incoming,
            bars.get(outgoing["secid"], []),
            bars.get(incoming["secid"], []),
            expiry_buffer_days=expiry_buffer_days,
            volume_crossover_sessions=volume_crossover_sessions,
        ))
    return {
        "schema_version": 1,
        "source": "user-supplied MOEX ISS data plus explicitly verified expiry metadata",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "roll_pairs": results,
        "continuous_series_created": False,
        "limitations": [
            "Do not infer expiration dates from month codes; provide verified contract expiry dates.",
            "Adjacent expiry histories must overlap to estimate roll gaps and volume crossover.",
            "Historical data access may require an MOEX ISS subscription; verify access before bulk retrieval.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="JSON with contracts and daily_bars")
    parser.add_argument("--output", default="carver-moex-roll-audit.json")
    parser.add_argument("--expiry-buffer-days", type=int, default=5)
    parser.add_argument("--volume-crossover-sessions", type=int, default=2)
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = audit_roll_calendar(
        payload,
        expiry_buffer_days=args.expiry_buffer_days,
        volume_crossover_sessions=args.volume_crossover_sessions,
    )
    output = Path(args.output)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(output), "roll_pairs": len(report["roll_pairs"]),
                      "continuous_series_created": False}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
