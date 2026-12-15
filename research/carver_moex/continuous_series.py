"""Build an additive back-adjusted continuous futures series from audited rolls.

This is a research data transformation only. It does not estimate executable
roll costs, P/L, or trading signals.
"""
from __future__ import annotations

from datetime import date
from typing import Any


def build_back_adjusted_continuous_series(
    contracts: list[dict],
    daily_bars: dict[str, list[dict]],
    roll_audit: dict,
) -> dict:
    """Stitch adjacent contracts at audited roll dates and back-adjust earlier bars."""
    ordered = sorted(contracts, key=lambda item: date.fromisoformat(item["expiry_date"]))
    pairs = roll_audit.get("roll_pairs", [])
    if len(ordered) < 2 or len(pairs) != len(ordered) - 1:
        raise ValueError("roll audit must contain one result for every adjacent contract pair")

    def index(secid: str) -> dict[date, dict]:
        rows = daily_bars.get(secid, [])
        result = {}
        for row in rows:
            day = date.fromisoformat(str(row["begin"])[:10])
            if day in result:
                raise ValueError(f"duplicate candle date for {secid}: {day}")
            result[day] = row
        return result

    indexes = {item["secid"]: index(item["secid"]) for item in ordered}
    roll_dates: list[date] = []
    roll_gaps: list[dict[str, Any]] = []
    for i, pair in enumerate(pairs):
        old_id, new_id = ordered[i]["secid"], ordered[i + 1]["secid"]
        if pair.get("outgoing_secid") != old_id or pair.get("incoming_secid") != new_id:
            raise ValueError("roll audit pair order does not match verified contract order")
        roll_day = date.fromisoformat(pair["proposed_roll_date"])
        if roll_dates and roll_day <= roll_dates[-1]:
            raise ValueError("roll dates must be strictly increasing")
        old_row, new_row = indexes[old_id].get(roll_day), indexes[new_id].get(roll_day)
        if old_row is None or new_row is None:
            raise ValueError(f"both contracts need a candle on proposed roll date {roll_day}")
        old_close, new_close = float(old_row["close"]), float(new_row["close"])
        gap = new_close - old_close
        roll_dates.append(roll_day)
        roll_gaps.append({
            "outgoing_secid": old_id,
            "incoming_secid": new_id,
            "roll_date": roll_day.isoformat(),
            "outgoing_close": old_close,
            "incoming_close": new_close,
            "additive_adjustment": gap,
        })

    stitched = []
    for i, contract in enumerate(ordered):
        secid = contract["secid"]
        start = roll_dates[i - 1] if i > 0 else None
        end = roll_dates[i] if i < len(roll_dates) else None
        for day, row in sorted(indexes[secid].items()):
            if start is not None and day < start:
                continue
            if end is not None and day >= end:
                continue
            stitched.append({
                "date": day,
                "secid": secid,
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row.get("volume") or 0),
            })

    stitched.sort(key=lambda row: row["date"])
    seen = set()
    for row in stitched:
        if row["date"] in seen:
            raise ValueError(f"continuous series contains duplicate date {row['date']}")
        seen.add(row["date"])

    # Back-adjust earlier contracts by the sum of all later roll gaps.
    for row in stitched:
        adjustment = sum(
            item["additive_adjustment"]
            for item in roll_gaps
            if row["date"] < date.fromisoformat(item["roll_date"])
        )
        row["adjustment"] = adjustment
        for field in ("open", "high", "low", "close"):
            row[f"adjusted_{field}"] = row[field] + adjustment
        row["date"] = row["date"].isoformat()

    return {
        "schema_version": 1,
        "method": "back-adjusted additive close-gap method",
        "roll_count": len(roll_gaps),
        "bar_count": len(stitched),
        "first_date": stitched[0]["date"] if stitched else None,
        "last_date": stitched[-1]["date"] if stitched else None,
        "rolls": roll_gaps,
        "bars": stitched,
        "limitations": [
            "Adjustment uses same-day close differences on proposed roll dates, not executable spread or transaction cost.",
            "Historical prices are revised by future roll gaps; this series is for research, not order pricing.",
            "The available sample is limited to the supplied contract histories and dates.",
            "Exchange-session completeness and contract specifications require separate validation.",
        ],
    }
