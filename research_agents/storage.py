from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any

SCANNER_KEY = "langgraph_independent_market_scanner"


def connect_database():
    import psycopg

    url = os.getenv("SUPABASE_DB_URL")
    if not url:
        raise RuntimeError("SUPABASE_DB_URL is not configured")
    return psycopg.connect(url, sslmode="require")


def universe_fingerprint(instruments: list[dict[str, Any]]) -> str:
    canonical = [
        {"symbol": item["symbol"], "instrument_type": item["instrument_type"]}
        for item in sorted(instruments, key=lambda value: value["symbol"])
    ]
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def rotate_universe(instruments: list[dict[str, Any]], offset: int) -> list[dict[str, Any]]:
    if not instruments:
        return []
    start = offset % len(instruments)
    return instruments[start:] + instruments[:start]


def next_scan_offset(offset: int, scanned: int, universe_size: int) -> int:
    if universe_size <= 0:
        return 0
    return (offset + max(0, scanned)) % universe_size


def load_scan_offset(connection, instruments: list[dict[str, Any]]) -> int:
    fingerprint = universe_fingerprint(instruments)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT universe_fingerprint, next_offset FROM moex.research_agent_scan_state "
            "WHERE scanner_key = %s",
            (SCANNER_KEY,),
        )
        row = cursor.fetchone()
    if not row or row[0] != fingerprint:
        return 0
    return int(row[1]) % max(1, len(instruments))


def _parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def persist_scan_result(connection, run_id: int, report: dict[str, Any],
                        start_offset: int, universe_size: int,
                        instruments: list[dict[str, Any]]) -> None:
    from psycopg.types.json import Jsonb

    history = report["history_discovery"]
    created_at = datetime.fromisoformat(history["created_at"].replace("Z", "+00:00"))
    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO moex.research_agent_scan_runs (
                    run_id, created_at, scan_status, universe_total,
                    instruments_scanned, history_valid_and_fresh,
                    stale_or_old_history, errors_count, candidates_count,
                    elapsed_seconds, report
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id) DO UPDATE SET
                    created_at = EXCLUDED.created_at,
                    scan_status = EXCLUDED.scan_status,
                    universe_total = EXCLUDED.universe_total,
                    instruments_scanned = EXCLUDED.instruments_scanned,
                    history_valid_and_fresh = EXCLUDED.history_valid_and_fresh,
                    stale_or_old_history = EXCLUDED.stale_or_old_history,
                    errors_count = EXCLUDED.errors_count,
                    candidates_count = EXCLUDED.candidates_count,
                    elapsed_seconds = EXCLUDED.elapsed_seconds,
                    report = EXCLUDED.report,
                    persisted_at = now()
                """,
                (
                    run_id, created_at, history["status"], history["universe_total"],
                    history["instruments_scanned"], history["history_valid_and_fresh"],
                    history["stale_or_old_history"], history["errors_count"],
                    history["candidates_count"], history["elapsed_seconds"], Jsonb(report),
                ),
            )
            for candidate in history.get("candidates", []):
                cursor.execute(
                    """
                    INSERT INTO moex.research_agent_candidates (
                        run_id, symbol, instrument_type, direction, trigger,
                        daily_momentum_pct, volume_ratio_20d, breakout_reference,
                        daily_close, last_h1_at, last_d1_at, candidate
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (run_id, symbol) DO UPDATE SET
                        instrument_type = EXCLUDED.instrument_type,
                        direction = EXCLUDED.direction,
                        trigger = EXCLUDED.trigger,
                        daily_momentum_pct = EXCLUDED.daily_momentum_pct,
                        volume_ratio_20d = EXCLUDED.volume_ratio_20d,
                        breakout_reference = EXCLUDED.breakout_reference,
                        daily_close = EXCLUDED.daily_close,
                        last_h1_at = EXCLUDED.last_h1_at,
                        last_d1_at = EXCLUDED.last_d1_at,
                        candidate = EXCLUDED.candidate
                    """,
                    (
                        run_id, candidate["symbol"], candidate["instrument_type"],
                        candidate["direction"], candidate["trigger"],
                        candidate.get("daily_momentum_pct"), candidate.get("volume_ratio_20d"),
                        candidate.get("breakout_reference"), candidate.get("daily_close"),
                        _parse_timestamp(candidate.get("last_h1_at")),
                        _parse_timestamp(candidate.get("last_d1_at")),
                        Jsonb(candidate),
                    ),
                )
            fingerprint = universe_fingerprint(instruments)
            if fingerprint:
                cursor.execute(
                    """
                    INSERT INTO moex.research_agent_scan_state
                        (scanner_key, universe_fingerprint, next_offset, updated_at)
                    VALUES (%s, %s, %s, now())
                    ON CONFLICT (scanner_key) DO UPDATE SET
                        universe_fingerprint = EXCLUDED.universe_fingerprint,
                        next_offset = EXCLUDED.next_offset,
                        updated_at = now()
                    """,
                    (
                        SCANNER_KEY, fingerprint,
                        next_scan_offset(start_offset, history.get("universe_slots_consumed", history["instruments_scanned"]), universe_size),
                    ),
                )


def load_instrument_stoplist(connection) -> list[dict[str, Any]]:
    """Return instruments currently quarantined or permanently excluded."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT symbol, instrument_type, status, reason, failure_count_7d,
                   quarantine_until, last_failure_at
            FROM moex.research_agent_instrument_stoplist
            WHERE status = 'permanent'
               OR (status = 'quarantine' AND quarantine_until > now())
            ORDER BY status DESC, last_failure_at DESC
            """
        )
        rows = cursor.fetchall()
    return [
        {
            "symbol": row[0], "instrument_type": row[1], "status": row[2],
            "reason": row[3], "failure_count_7d": row[4],
            "quarantine_until": row[5].isoformat() if row[5] else None,
            "last_failure_at": row[6].isoformat() if row[6] else None,
        }
        for row in rows
    ]


def _stoplist_counter_key(status: str) -> str:
    """Map database status values to stable report counter names."""
    return "quarantined" if status == "quarantine" else status


def persist_instrument_stoplist(connection, run_id: int, failures: list[dict[str, Any]],
                                recovered_symbols: list[str]) -> dict[str, int]:
    """Quarantine failures; permanently exclude only after repeated eligible evidence."""
    from psycopg.types.json import Jsonb

    counts = {"quarantined": 0, "permanent": 0, "recovered": 0}
    with connection.transaction():
        with connection.cursor() as cursor:
            for symbol in sorted(set(recovered_symbols)):
                cursor.execute(
                    """
                    DELETE FROM moex.research_agent_instrument_stoplist
                    WHERE symbol = %s AND status = 'quarantine'
                    """,
                    (symbol,),
                )
                counts["recovered"] += max(0, cursor.rowcount)
            for item in failures:
                symbol = item.get("symbol")
                if not symbol:
                    continue
                cursor.execute(
                    """
                    SELECT status, failure_count_7d, first_failure_at,
                           last_failure_at, last_run_id, evidence
                    FROM moex.research_agent_instrument_stoplist
                    WHERE symbol = %s
                    FOR UPDATE
                    """,
                    (symbol,),
                )
                old = cursor.fetchone()
                if old and old[0] == "permanent":
                    continue
                now = datetime.now(timezone.utc)
                same_run = bool(old and old[4] == run_id)
                eligible = bool(item.get("permanent_eligible"))
                previous_eligible = bool(old and (old[5] or {}).get("permanent_eligible"))
                within_window = bool(old and old[3] and (now - old[3]).total_seconds() <= 7 * 86400)
                if not old or not within_window:
                    failure_count = 1 if eligible else 0
                    first_failure = now
                elif same_run:
                    failure_count = old[1]
                    first_failure = old[2]
                elif eligible:
                    failure_count = (old[1] if previous_eligible else 0) + 1
                    first_failure = old[2] if previous_eligible else now
                else:
                    failure_count = old[1] if previous_eligible else 0
                    first_failure = old[2] if previous_eligible else now
                status = "permanent" if eligible and failure_count >= 3 else "quarantine"
                minutes = max(5, min(1440, int(item.get("quarantine_minutes", 360))))
                evidence = {
                    "permanent_eligible": eligible,
                    "last_evidence": item.get("evidence") or {},
                    "last_run_id": run_id,
                }
                cursor.execute(
                    """
                    INSERT INTO moex.research_agent_instrument_stoplist (
                        symbol, instrument_type, status, reason, failure_count_7d,
                        first_failure_at, last_failure_at, quarantine_until,
                        last_run_id, evidence, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, now(),
                              CASE WHEN %s = 'permanent' THEN NULL
                                   ELSE now() + (%s * interval '1 minute') END,
                              %s, %s, now())
                    ON CONFLICT (symbol) DO UPDATE SET
                        instrument_type = EXCLUDED.instrument_type,
                        status = EXCLUDED.status,
                        reason = EXCLUDED.reason,
                        failure_count_7d = EXCLUDED.failure_count_7d,
                        first_failure_at = EXCLUDED.first_failure_at,
                        last_failure_at = now(),
                        quarantine_until = EXCLUDED.quarantine_until,
                        last_run_id = EXCLUDED.last_run_id,
                        evidence = EXCLUDED.evidence,
                        updated_at = now()
                    """,
                    (
                        symbol, item.get("instrument_type", "unknown"), status,
                        item.get("reason", "quote_or_liquidity_failure"),
                        failure_count, first_failure, status, minutes, run_id, Jsonb(evidence),
                    ),
                )
                counts[_stoplist_counter_key(status)] += 1
    return counts


def load_pending_filter_observations(connection, *, limit: int = 200) -> list[dict[str, Any]]:
    """Load unfinished rejected/passed ideas for forward H1 outcome measurement."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT observation_key, symbol, instrument_type, direction, trigger,
                   rejected_at, rejection_reason, observed_at, observed_h1_at,
                   reference_price, reference_source, market_snapshot, ai_status
            FROM moex.research_agent_filter_observations
            WHERE cardinality(completed_horizons) < 4
              AND observed_at >= now() - interval '14 days'
              AND (last_checked_at IS NULL OR last_checked_at < now() - interval '30 minutes')
            ORDER BY last_checked_at ASC NULLS FIRST, observed_h1_at ASC
            LIMIT %s
            """,
            (max(1, min(1000, int(limit))),),
        )
        rows = cursor.fetchall()
    names = (
        "observation_key", "symbol", "instrument_type", "direction", "trigger",
        "rejected_at", "rejection_reason", "observed_at", "observed_h1_at",
        "reference_price", "reference_source", "market_snapshot", "ai_status",
    )
    result = []
    for row in rows:
        item = dict(zip(names, row))
        for key in ("observed_at", "observed_h1_at"):
            if item.get(key):
                item[key] = item[key].isoformat()
        result.append(item)
    return result


def persist_filter_tracking(connection, run_id: int,
                            observations: list[dict[str, Any]],
                            outcome_updates: list[dict[str, Any]]) -> None:
    """Persist new observations and incremental horizon results transactionally."""
    from psycopg.types.json import Jsonb

    with connection.transaction():
        with connection.cursor() as cursor:
            for item in observations:
                observed_at = _parse_timestamp(item.get("observation_at"))
                observed_h1_at = _parse_timestamp(item.get("observed_h1_at"))
                if not observed_at or not observed_h1_at:
                    continue
                try:
                    reference_price = float(item["reference_price"])
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                if reference_price <= 0:
                    continue
                cursor.execute(
                    """
                    INSERT INTO moex.research_agent_filter_observations (
                        observation_key, first_run_id, symbol, instrument_type,
                        direction, trigger, rejected_at, rejection_reason,
                        observed_at, observed_h1_at, reference_price,
                        reference_source, market_snapshot, ai_status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (observation_key) DO UPDATE SET
                        ai_status = COALESCE(EXCLUDED.ai_status,
                            moex.research_agent_filter_observations.ai_status),
                        updated_at = now()
                    """,
                    (
                        item["observation_key"], run_id, item["symbol"],
                        item.get("instrument_type", "unknown"), item["direction"],
                        item["trigger"], item.get("rejected_at"),
                        item.get("rejection_reason"), observed_at, observed_h1_at,
                        reference_price, item.get("reference_source", "last_closed_h1_close"),
                        Jsonb(item), item.get("ai_status"),
                    ),
                )
            for update in outcome_updates:
                cursor.execute(
                    """
                    UPDATE moex.research_agent_filter_observations
                    SET outcomes = outcomes || %s,
                        completed_horizons = (
                            SELECT ARRAY(
                                SELECT DISTINCT horizon
                                FROM unnest(completed_horizons || %s::integer[]) AS u(horizon)
                                ORDER BY horizon
                            )
                        ),
                        last_checked_at = now(),
                        updated_at = now()
                    WHERE observation_key = %s
                    """,
                    (
                        Jsonb(update.get("outcomes") or {}),
                        update.get("completed_horizons") or [],
                        update["observation_key"],
                    ),
                )
