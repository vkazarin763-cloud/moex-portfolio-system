from datetime import datetime, timezone
import sqlite3

from signal_hub.collection_audit import (
    ensure_schema,
    record_candidate,
    rolling_24h_report,
)


def test_rolling_24h_audit_deduplicates_repeated_scans_and_counts_ai_review():
    db = sqlite3.connect(":memory:")
    ensure_schema(db)
    now = datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)
    signal = {
        "raw_text": "SBER LONG цель ???",
        "published_at": "2026-12-07T17:55:00+00:00",
    }

    for _ in range(3):
        record_candidate(
            db,
            source="telegram-signals-moex",
            source_url="https://t.me/example/123",
            signal=signal,
            actionable=True,
            review_reasons=["unparsed_target_marker"],
            observed_at=now.isoformat(),
        )

    report = rolling_24h_report(db, now)

    assert report["unique_messages_detected"] == 1
    assert report["actionable_signal_candidates"] == 1
    assert report["messages_requiring_ai_review"] == 1
    assert report["observations_including_repeats"] == 3
    assert report["review_reasons"] == {"unparsed_target_marker": 1}
    assert db.execute(
        "SELECT COUNT(*) FROM collection_message_audit"
    ).fetchone()[0] == 1
    db.close()


def test_rolling_24h_audit_excludes_messages_first_seen_before_window():
    db = sqlite3.connect(":memory:")
    ensure_schema(db)
    now = datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)
    record_candidate(
        db,
        source="source-a",
        source_url="https://example.com/post/1",
        signal={"raw_text": "SBER LONG", "published_at": "2026-12-06T10:00:00+00:00"},
        actionable=True,
        review_reasons=[],
        observed_at="2026-12-06T17:59:00+00:00",
    )

    report = rolling_24h_report(db, now)

    assert report["unique_messages_detected"] == 0
    assert report["actionable_signal_candidates"] == 0
    assert report["messages_requiring_ai_review"] == 0
    db.close()
