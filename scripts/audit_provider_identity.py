#!/usr/bin/env python3
"""Read-only audit of provider identity fields in data/signals.sqlite3.

This script never writes to the database and never emits signal text or trade data.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

DB = Path("data/signals.sqlite3")
OUT = Path("provider-identity-audit.json")
NOW = datetime.now(timezone.utc)


def parse_dt(value: str | None):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def norm(value: str | None) -> str:
    return " ".join((value or "").strip().lower().split())


def url_identity(value: str | None) -> str:
    if not value:
        return "(missing)"
    parsed = urlparse(value)
    host = (parsed.netloc or "").lower()
    parts = [p for p in (parsed.path or "").split("/") if p]
    if "t.me" in host and parts:
        if parts[0] == "s" and len(parts) > 1:
            return "t.me/" + parts[1]
        return "t.me/" + parts[0]
    return host + ("/" + parts[0] if parts else "")


def telegram_channel(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlparse(value)
    if "t.me" not in (parsed.netloc or "").lower():
        return None
    parts = [p for p in (parsed.path or "").split("/") if p]
    if parts and parts[0] == "s":
        parts = parts[1:]
    if not parts or parts[0].lower() in {"share", "joinchat", "addstickers", "proxy"}:
        return None
    return parts[0].lstrip("@")


def safe_count(rows, key):
    counts = Counter(key(row) for row in rows)
    return [{"identity": k, "records": v} for k, v in counts.most_common()]


def main():
    if not DB.exists():
        raise SystemExit(f"Database not found: {DB}")
    uri = f"file:{DB.resolve()}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    try:
        tables = {r["name"] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if not {"signals", "signal_observations"}.issubset(tables):
            raise SystemExit("Required signal tables are missing")

        signals = [dict(r) for r in con.execute(
            """SELECT signal_id, source, source_url, author, published_at, collected_at,
                      instrument, direction
               FROM signals"""
        )]
        observations = [dict(r) for r in con.execute(
            """SELECT canonical_signal_id, source, source_url, first_seen_at,
                      last_seen_at, seen_count
               FROM signal_observations"""
        )]
    finally:
        con.close()

    cutoffs = {
        "last_7_days": NOW - timedelta(days=7),
        "last_30_days": NOW - timedelta(days=30),
    }

    def recent(row, field, cutoff):
        dt = parse_dt(row.get(field))
        return dt is not None and dt >= cutoff

    report = {
        "generated_at_utc": NOW.isoformat(),
        "database": str(DB),
        "database_size_bytes": DB.stat().st_size,
        "privacy": "No raw signal text, prices, trade records, tokens, or secrets included.",
        "totals": {
            "signals": len(signals),
            "observations": len(observations),
            "signal_sources": len({r.get("source") for r in signals}),
            "observation_sources": len({r.get("source") for r in observations}),
        },
        "schema_notes": {
            "signals_has_author": "author" in (signals[0].keys() if signals else []),
            "observations_has_author": "author" in (observations[0].keys() if observations else []),
            "observation_identity_fields": ["source", "source_url"],
            "limitation": (
                "signal_observations has no author column; author attribution is available "
                "only on canonical signals rows, not separately for each observation."
            ),
        },
        "windows": {},
    }

    for label, cutoff in cutoffs.items():
        srows = [r for r in signals if recent(r, "collected_at", cutoff)]
        orows = [r for r in observations if recent(r, "last_seen_at", cutoff)]

        by_source = defaultdict(list)
        for r in srows:
            by_source[r.get("source") or "(missing)"].append(r)

        source_report = []
        for source, rows in sorted(by_source.items()):
            authors = {norm(r.get("author")) for r in rows if norm(r.get("author"))}
            missing_authors = sum(not norm(r.get("author")) for r in rows)
            identities = {url_identity(r.get("source_url")) for r in rows}
            source_report.append({
                "source": source,
                "signal_rows": len(rows),
                "distinct_authors": len(authors),
                "missing_author_rows": missing_authors,
                "distinct_url_identities": len(identities),
                "author_examples": sorted(authors)[:20],
                "url_identity_examples": sorted(identities)[:20],
            })

        obs_by_source = defaultdict(list)
        for r in orows:
            obs_by_source[r.get("source") or "(missing)"].append(r)

        observation_report = []
        for source, rows in sorted(obs_by_source.items()):
            identities = {url_identity(r.get("source_url")) for r in rows}
            channels = {telegram_channel(r.get("source_url")) for r in rows}
            channels.discard(None)
            observation_report.append({
                "source": source,
                "observation_rows": len(rows),
                "distinct_url_identities": len(identities),
                "telegram_channels_detected": len(channels),
                "telegram_channel_examples": sorted(channels)[:30],
                "url_identity_examples": sorted(identities)[:30],
            })

        smartlab = [r for r in srows if (r.get("source") or "").lower() == "smart-lab"]
        smartlab_authors = sorted({norm(r.get("author")) for r in smartlab if norm(r.get("author"))})
        telegram_obs = [r for r in orows if telegram_channel(r.get("source_url"))]
        report["windows"][label] = {
            "cutoff_utc": cutoff.isoformat(),
            "signal_rows": len(srows),
            "observation_rows": len(orows),
            "signals_by_source": source_report,
            "observations_by_source": observation_report,
            "smartlab": {
                "signal_rows": len(smartlab),
                "distinct_authors": len(smartlab_authors),
                "missing_author_rows": sum(not norm(r.get("author")) for r in smartlab),
                "author_examples": smartlab_authors[:50],
                "note": "Author count is based on canonical signal rows only.",
            },
            "telegram": {
                "observation_rows_with_detectable_channel_url": len(telegram_obs),
                "distinct_channels_detected": len({telegram_channel(r.get("source_url")) for r in telegram_obs}),
                "channel_examples": sorted({telegram_channel(r.get("source_url")) for r in telegram_obs})[:50],
            },
        }

    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(OUT),
        "database_size_bytes": report["database_size_bytes"],
        "totals": report["totals"],
        "last_7_days": {
            "signal_rows": report["windows"]["last_7_days"]["signal_rows"],
            "observation_rows": report["windows"]["last_7_days"]["observation_rows"],
            "smartlab": report["windows"]["last_7_days"]["smartlab"],
            "telegram": report["windows"]["last_7_days"]["telegram"],
        },
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
