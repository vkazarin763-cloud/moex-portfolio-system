from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone


SCHEMA = """
CREATE TABLE IF NOT EXISTS collection_message_audit (
    message_key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_url TEXT NOT NULL,
    published_at TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    seen_count INTEGER NOT NULL DEFAULT 1,
    actionable INTEGER NOT NULL,
    needs_ai_review INTEGER NOT NULL,
    review_reasons TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_collection_message_audit_first_seen
    ON collection_message_audit(first_seen_at);
"""


def _normalized_text(value: str) -> str:
    value = (value or "").lower()
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"@[a-z0-9_]+", " ", value)
    value = re.sub(r"(?:👍|🔥|❤|❤️|👏|💬)\s*\d+", " ", value)
    value = re.sub(r"\b\d+\s*(?:views?|просмотр(?:а|ов)?)\b", " ", value)
    value = re.sub(r"\s+\d{1,2}:\d{2}\s*$", " ", value)
    value = re.sub(r"[^\w]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def ensure_schema(db: sqlite3.Connection) -> None:
    db.executescript(SCHEMA)


def record_candidate(
    db: sqlite3.Connection,
    *,
    source: str,
    source_url: str,
    signal: dict,
    actionable: bool,
    review_reasons: list[str],
    observed_at: str,
) -> None:
    """Persist only deduplication metadata, never raw publication text."""
    raw_text = str(signal.get("raw_text") or "")
    published_at = str(signal.get("published_at") or "")
    identity = {
        "source": source,
        "source_url": source_url,
        "published_at": published_at,
        "normalized_text": _normalized_text(raw_text),
    }
    encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    message_key = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    reasons = sorted(set(review_reasons))
    db.execute(
        """
        INSERT INTO collection_message_audit
            (message_key,source,source_url,published_at,first_seen_at,last_seen_at,
             seen_count,actionable,needs_ai_review,review_reasons)
        VALUES(?,?,?,?,?,?,1,?,?,?)
        ON CONFLICT(message_key) DO UPDATE SET
            last_seen_at=excluded.last_seen_at,
            seen_count=collection_message_audit.seen_count+1,
            actionable=excluded.actionable,
            needs_ai_review=excluded.needs_ai_review,
            review_reasons=excluded.review_reasons
        """,
        (
            message_key, source, source_url, published_at or None, observed_at,
            observed_at, int(actionable), int(bool(reasons)),
            json.dumps(reasons, ensure_ascii=False),
        ),
    )


def rolling_24h_report(db: sqlite3.Connection, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=24)).isoformat()
    ensure_schema(db)
    db.execute(
        "DELETE FROM collection_message_audit WHERE first_seen_at < ?",
        ((now - timedelta(days=45)).isoformat(),),
    )
    totals = db.execute(
        """
        SELECT COUNT(*), COALESCE(SUM(actionable),0),
               COALESCE(SUM(needs_ai_review),0),
               COALESCE(SUM(seen_count),0)
        FROM collection_message_audit
        WHERE first_seen_at >= ?
        """,
        (cutoff,),
    ).fetchone()
    by_source = db.execute(
        """
        SELECT source, COUNT(*), COALESCE(SUM(actionable),0),
               COALESCE(SUM(needs_ai_review),0)
        FROM collection_message_audit
        WHERE first_seen_at >= ?
        GROUP BY source ORDER BY source
        """,
        (cutoff,),
    ).fetchall()
    reason_rows = db.execute(
        """
        SELECT review_reasons FROM collection_message_audit
        WHERE first_seen_at >= ? AND needs_ai_review=1
        """,
        (cutoff,),
    ).fetchall()
    reason_counts: dict[str, int] = {}
    for (encoded_reasons,) in reason_rows:
        try:
            reasons = json.loads(encoded_reasons or "[]")
        except (TypeError, ValueError):
            reasons = []
        for reason in reasons:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1

    return {
        "window": "rolling_24h",
        "window_start_utc": cutoff,
        "window_end_utc": now.isoformat(),
        "unique_messages_detected": int(totals[0] or 0),
        "actionable_signal_candidates": int(totals[1] or 0),
        "messages_requiring_ai_review": int(totals[2] or 0),
        "observations_including_repeats": int(totals[3] or 0),
        "review_reasons": reason_counts,
        "by_source": {
            source: {
                "unique_messages": int(messages),
                "actionable_candidates": int(actionable),
                "needs_ai_review": int(review),
            }
            for source, messages, actionable, review in by_source
        },
        "counting_note": (
            "Counts unique parser-detected candidate publications, not every item "
            "or post visible on a source page. Identity is source + source URL + "
            "published timestamp + normalized text. Raw text is not retained."
        ),
    }
