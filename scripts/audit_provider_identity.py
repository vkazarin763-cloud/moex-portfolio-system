#!/usr/bin/env python3
"""Read-only audit of provider attribution and exact repost detection.

Reads data/signals.sqlite3 in SQLite read-only mode. The report contains aggregate
counts only: no raw signal text, prices, trade records, tokens, or secrets.
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB = Path("data/signals.sqlite3")
OUT = Path("provider-identity-impact-audit.json")
NOW = datetime.now(timezone.utc)


def parse_dt(value: str | None):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def counts(rows, field):
    counter = Counter((r.get(field) or "(missing)") for r in rows)
    return [{"identity": k, "records": v} for k, v in counter.most_common()]


def duplicate_copy_stats(rows):
    """Count exact fingerprints shared by providers in a matching 10-minute window."""
    groups = defaultdict(lambda: defaultdict(set))
    for row in rows:
        fingerprint = row.get("content_fingerprint")
        provider = row.get("provider_id")
        published = parse_dt(row.get("published_at"))
        if not fingerprint or not provider or not published:
            continue
        key = (row.get("instrument"), row.get("direction"))
        groups[key][(fingerprint, published)].add(provider)

    # Compare only records for the same instrument/direction and within 10 minutes.
    records = []
    for row in rows:
        fp, provider, dt = (row.get("content_fingerprint"), row.get("provider_id"),
                            parse_dt(row.get("published_at")))
        if fp and provider and dt:
            records.append((row.get("instrument"), row.get("direction"), fp, provider, dt))
    copied_fingerprints = set()
    copied_record_groups = 0
    for i, left in enumerate(records):
        for right in records[i + 1:]:
            if left[0] != right[0] or left[1] != right[1] or left[2] != right[2]:
                continue
            if left[3] == right[3] or abs((left[4] - right[4]).total_seconds()) > 600:
                continue
            copied_fingerprints.add(left[2])
            copied_record_groups += 1
    return {
        "exact_copy_fingerprints_shared_across_providers": len(copied_fingerprints),
        "cross_provider_matching_pairs_within_10m": copied_record_groups,
        "note": "Exact normalized-text matches only; paraphrases and semantic copies are not detected.",
    }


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
        signal_columns = {r["name"] for r in con.execute("PRAGMA table_info(signals)")}
        observation_columns = {r["name"] for r in con.execute("PRAGMA table_info(signal_observations)")}
        signal_fields = ["signal_id", "source", "source_url", "author", "published_at",
                         "collected_at", "instrument", "direction"]
        for optional in ("provider_id", "content_fingerprint"):
            if optional in signal_columns:
                signal_fields.append(optional)
        observation_fields = ["canonical_signal_id", "source", "source_url",
                              "first_seen_at", "last_seen_at", "seen_count"]
        for optional in ("provider_id", "content_fingerprint"):
            if optional in observation_columns:
                observation_fields.append(optional)
        signals = [dict(r) for r in con.execute(
            "SELECT " + ",".join(signal_fields) + " FROM signals"
        )]
        observations = [dict(r) for r in con.execute(
            "SELECT " + ",".join(observation_fields) + " FROM signal_observations"
        )]
    finally:
        con.close()

    has_provider = "provider_id" in signal_columns and "provider_id" in observation_columns
    has_fingerprint = ("content_fingerprint" in signal_columns
                       and "content_fingerprint" in observation_columns)
    windows = {}
    for days in (7, 30):
        cutoff = NOW - timedelta(days=days)
        srows = [r for r in signals if (parse_dt(r.get("collected_at")) or
                 datetime.min.replace(tzinfo=timezone.utc)) >= cutoff]
        orows = [r for r in observations if (parse_dt(r.get("last_seen_at")) or
                 datetime.min.replace(tzinfo=timezone.utc)) >= cutoff]
        providers = {r.get("provider_id") for r in srows if r.get("provider_id")}
        observation_providers = {r.get("provider_id") for r in orows if r.get("provider_id")}
        source_groups = defaultdict(list)
        for row in srows:
            source_groups[row.get("source") or "(missing)"].append(row)
        by_source = []
        for source, rows in sorted(source_groups.items()):
            by_source.append({
                "source": source,
                "signals": len(rows),
                "distinct_provider_ids": len({r.get("provider_id") for r in rows if r.get("provider_id")}),
                "missing_provider_id_rows": sum(not r.get("provider_id") for r in rows),
                "distinct_authors": len({(r.get("author") or "").strip().lower()
                                         for r in rows if (r.get("author") or "").strip()}),
            })
        windows[f"last_{days}_days"] = {
            "cutoff_utc": cutoff.isoformat(),
            "signal_rows": len(srows),
            "observation_rows": len(orows),
            "distinct_signal_provider_ids": len(providers),
            "distinct_observation_provider_ids": len(observation_providers),
            "signals_by_source": by_source,
            "exact_copy_detection": duplicate_copy_stats(srows) if has_fingerprint else {
                "available": False, "reason": "content_fingerprint migration not present"
            },
            "timestamp_coverage": {
                "signals_missing_or_invalid_collected_at": sum(parse_dt(r.get("collected_at")) is None for r in signals),
                "observations_missing_or_invalid_last_seen_at": sum(parse_dt(r.get("last_seen_at")) is None for r in observations),
                "signal_oldest_collected_at": min((r.get("collected_at") for r in srows if r.get("collected_at")), default=None),
                "signal_newest_collected_at": max((r.get("collected_at") for r in srows if r.get("collected_at")), default=None),
            },
        }

    report = {
        "generated_at_utc": NOW.isoformat(),
        "database": str(DB),
        "database_size_bytes": DB.stat().st_size,
        "privacy": "Aggregate identities and counts only; no raw signal text, prices, trades, tokens, or secrets.",
        "schema": {
            "signals_provider_id": "provider_id" in signal_columns,
            "observations_provider_id": "provider_id" in observation_columns,
            "signals_content_fingerprint": "content_fingerprint" in signal_columns,
            "observations_content_fingerprint": "content_fingerprint" in observation_columns,
            "provider_identity_migration_ready": has_provider and has_fingerprint,
        },
        "totals": {
            "signals": len(signals),
            "observations": len(observations),
            "signal_sources": len({r.get("source") for r in signals}),
            "observation_sources": len({r.get("source") for r in observations}),
            "signals_with_provider_id": sum(bool(r.get("provider_id")) for r in signals),
            "observations_with_provider_id": sum(bool(r.get("provider_id")) for r in observations),
        },
        "windows": windows,
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(OUT),
        "schema": report["schema"],
        "totals": report["totals"],
        "last_7_days": windows["last_7_days"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
