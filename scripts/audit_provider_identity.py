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


def duplicate_copy_stats(rows, timestamp_field: str = "published_at"):
    """Count exact same-instrument/direction fingerprints across providers within 10m."""
    grouped = defaultdict(list)
    for row in rows:
        fingerprint = row.get("content_fingerprint")
        provider = row.get("provider_id")
        observed = parse_dt(row.get(timestamp_field))
        instrument, direction = row.get("instrument"), row.get("direction")
        if fingerprint and provider and observed and instrument and direction:
            grouped[(instrument, direction, fingerprint)].append((observed, provider))

    copied_fingerprints = set()
    copied_pairs = 0
    for (_, _, fingerprint), records in grouped.items():
        records.sort(key=lambda item: item[0])
        for index, (left_time, left_provider) in enumerate(records):
            for right_time, right_provider in records[index + 1:]:
                if (right_time - left_time).total_seconds() > 600:
                    break
                if left_provider != right_provider:
                    copied_fingerprints.add(fingerprint)
                    copied_pairs += 1
    return {
        "exact_copy_fingerprints_shared_across_providers": len(copied_fingerprints),
        "cross_provider_matching_pairs_within_10m": copied_pairs,
        "timestamp_basis": timestamp_field,
        "note": (
            "Exact normalized-text matches only, same instrument and direction, "
            "different provider IDs, within 10 minutes. Paraphrases and semantic copies are not detected."
        ),
    }


def _source_summary(rows, source_field: str, include_authors: bool = False):
    groups = defaultdict(list)
    for row in rows:
        groups[row.get(source_field) or "(missing)"].append(row)
    summary = []
    for source, source_rows in sorted(groups.items()):
        item = {
            "source": source,
            "records": len(source_rows),
            "distinct_provider_ids": len({
                row.get("provider_id") for row in source_rows if row.get("provider_id")
            }),
            "missing_provider_id_rows": sum(not row.get("provider_id") for row in source_rows),
        }
        if include_authors:
            authors = {
                (row.get("author") or "").strip().lower()
                for row in source_rows if (row.get("author") or "").strip()
            }
            item["distinct_authors"] = len(authors)
            item["missing_author_rows"] = sum(
                not (row.get("author") or "").strip() for row in source_rows
            )
        summary.append(item)
    return summary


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
        observation_columns = {
            r["name"] for r in con.execute("PRAGMA table_info(signal_observations)")
        }
        signal_fields = [
            "signal_id", "source", "source_url", "author", "published_at",
            "collected_at", "instrument", "direction",
        ]
        for optional in ("provider_id", "content_fingerprint"):
            if optional in signal_columns:
                signal_fields.append(optional)
        observation_fields = [
            "o.canonical_signal_id", "o.source", "o.source_url",
            "o.first_seen_at", "o.last_seen_at", "o.seen_count",
            "s.instrument", "s.direction", "s.published_at",
        ]
        if "author" in observation_columns:
            observation_fields.append("o.author")
        for optional in ("provider_id", "content_fingerprint"):
            if optional in observation_columns:
                observation_fields.append(f"o.{optional}")
        signals = [dict(r) for r in con.execute(
            "SELECT " + ",".join(signal_fields) + " FROM signals"
        )]
        observations = [dict(r) for r in con.execute(
            "SELECT " + ",".join(observation_fields) +
            " FROM signal_observations o LEFT JOIN signals s "
            "ON s.signal_id=o.canonical_signal_id"
        )]
    finally:
        con.close()

    has_provider = "provider_id" in signal_columns and "provider_id" in observation_columns
    has_fingerprint = (
        "content_fingerprint" in signal_columns
        and "content_fingerprint" in observation_columns
    )
    windows = {}
    for days in (7, 30):
        cutoff = NOW - timedelta(days=days)
        srows = [
            row for row in signals
            if (parse_dt(row.get("collected_at")) or
                datetime.min.replace(tzinfo=timezone.utc)) >= cutoff
        ]
        orows = [
            row for row in observations
            if (parse_dt(row.get("last_seen_at")) or
                datetime.min.replace(tzinfo=timezone.utc)) >= cutoff
        ]
        signal_providers = {
            row.get("provider_id") for row in srows if row.get("provider_id")
        }
        observation_providers = {
            row.get("provider_id") for row in orows if row.get("provider_id")
        }
        windows[f"last_{days}_days"] = {
            "cutoff_utc": cutoff.isoformat(),
            "signal_rows": len(srows),
            "observation_rows": len(orows),
            "distinct_signal_provider_ids": len(signal_providers),
            "distinct_observation_provider_ids": len(observation_providers),
            "signals_by_source": _source_summary(srows, "source", include_authors=True),
            "observations_by_source": _source_summary(orows, "source", include_authors=True),
            "exact_copy_detection_signals": (
                duplicate_copy_stats(srows, "published_at") if has_fingerprint else {
                    "available": False, "reason": "content_fingerprint migration not present"
                }
            ),
            "exact_copy_detection_observations": (
                duplicate_copy_stats(orows, "last_seen_at") if has_fingerprint else {
                    "available": False, "reason": "content_fingerprint migration not present"
                }
            ),
            "timestamp_coverage": {
                "signals_missing_or_invalid_collected_at": sum(
                    parse_dt(row.get("collected_at")) is None for row in signals
                ),
                "signals_missing_or_invalid_published_at": sum(
                    parse_dt(row.get("published_at")) is None for row in signals
                ),
                "observations_missing_or_invalid_first_seen_at": sum(
                    parse_dt(row.get("first_seen_at")) is None for row in observations
                ),
                "observations_missing_or_invalid_last_seen_at": sum(
                    parse_dt(row.get("last_seen_at")) is None for row in observations
                ),
                "signal_oldest_collected_at": min(
                    (row.get("collected_at") for row in srows if row.get("collected_at")),
                    default=None,
                ),
                "signal_newest_collected_at": max(
                    (row.get("collected_at") for row in srows if row.get("collected_at")),
                    default=None,
                ),
            },
        }

    report = {
        "generated_at_utc": NOW.isoformat(),
        "database": str(DB),
        "database_size_bytes": DB.stat().st_size,
        "privacy": (
            "Aggregate identities and counts only; no raw signal text, prices, "
            "trade records, tokens, or secrets."
        ),
        "schema": {
            "signals_provider_id": "provider_id" in signal_columns,
            "observations_author": "author" in observation_columns,
            "observations_provider_id": "provider_id" in observation_columns,
            "signals_content_fingerprint": "content_fingerprint" in signal_columns,
            "observations_content_fingerprint": "content_fingerprint" in observation_columns,
            "provider_identity_migration_ready": has_provider and has_fingerprint,
        },
        "totals": {
            "signals": len(signals),
            "observations": len(observations),
            "signal_sources": len({row.get("source") for row in signals}),
            "observation_sources": len({row.get("source") for row in observations}),
            "signals_with_provider_id": sum(bool(row.get("provider_id")) for row in signals),
            "observations_with_provider_id": sum(bool(row.get("provider_id")) for row in observations),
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
