from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

MAX_AGE = timedelta(hours=72)
FUTURE_TOLERANCE = timedelta(minutes=5)
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,39}@[A-Z0-9_-]{2,12}$")
_ALLOWED_MARKETS = {"MISX", "FORTS", "RTSX", "RUSX"}


def _timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def build_public_feed(
    database_path: str | Path = "data/signals.sqlite3",
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build a minimal, sanitized feed. Never exports raw posts or personal metadata."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    current = current.astimezone(timezone.utc)
    path = Path(database_path)
    if not path.exists():
        raise FileNotFoundError(f"Signal database not found: {path}")

    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        rows = db.execute(
            """
            SELECT s.signal_id, s.instrument, s.direction, s.published_at,
                   s.collected_at, s.horizon, s.timeframe, s.entry_price,
                   s.stop_price, s.target_prices
            FROM signals AS s
            WHERE s.direction IN ('LONG', 'SHORT')
              AND s.instrument IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM option_ideas AS o WHERE o.signal_id = s.signal_id
              )
              AND NOT EXISTS (
                  SELECT 1 FROM paper_tracking_exclusions AS x
                  WHERE x.signal_id = s.signal_id
              )
            ORDER BY COALESCE(s.published_at, s.collected_at) DESC, s.signal_id
            """
        ).fetchall()
    finally:
        db.close()

    signals: list[dict[str, Any]] = []
    for row in rows:
        instrument = str(row["instrument"] or "").strip().upper()
        if not _SYMBOL.fullmatch(instrument):
            continue
        market = instrument.rsplit("@", 1)[-1]
        if market not in _ALLOWED_MARKETS:
            continue

        direction = str(row["direction"] or "").upper()
        if direction not in {"LONG", "SHORT"}:
            continue

        created = _timestamp(row["published_at"]) or _timestamp(row["collected_at"])
        if created is None or created > current + FUTURE_TOLERANCE:
            continue
        if current - created > MAX_AGE:
            continue

        try:
            targets = json.loads(row["target_prices"] or "[]")
        except (TypeError, json.JSONDecodeError):
            targets = []
        if not isinstance(targets, list):
            targets = []

        signals.append({
            "signal_id": str(row["signal_id"]),
            "instrument": instrument,
            "instrument_type": "stock" if market == "MISX" else "future",
            "direction": direction,
            "signal_created_at": created.isoformat().replace("+00:00", "Z"),
            "horizon": row["horizon"],
            "timeframe": row["timeframe"],
            "entry_price": row["entry_price"],
            "stop_price": row["stop_price"],
            "target_prices": targets,
        })

    return {
        "schema_version": 1,
        "generated_at": current.isoformat().replace("+00:00", "Z"),
        "signal_count": len(signals),
        "signals": signals,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export a sanitized public LONG/SHORT signal feed")
    parser.add_argument("--database", default="data/signals.sqlite3")
    parser.add_argument("--output", default="data/public_signal_feed.json")
    args = parser.parse_args()

    feed = build_public_feed(args.database)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(feed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "output": str(output),
        "signal_count": feed["signal_count"],
        "generated_at": feed["generated_at"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
