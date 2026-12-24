
import json
import os
from pathlib import Path
from datetime import datetime, timezone

def main():
    path = Path("/opt/moex/runtime/impulse/live-status.json")
    if not path.exists():
        raise RuntimeError("Snapshot missing")

    report = json.loads(path.read_text())

    if report.get("version") != 1:
        raise ValueError("Invalid snapshot version")

    if report.get("phase") not in ("running", "finished", "interrupted"):
        raise ValueError("Snapshot is not publishable")

    if report.get("trade_enabled") is not False:
        raise ValueError("Paper-only guard rejected snapshot")

    stamp = datetime.fromisoformat(report["saved_at"])
    if stamp.utcoffset() is None:
        raise ValueError("Timezone required")
    age = (datetime.now(timezone.utc) - stamp).total_seconds()
    if age < -30 or (report["phase"] == "running" and age > 120):
        raise ValueError("Snapshot is stale or future")

    import psycopg
    from psycopg.types.json import Jsonb

    with psycopg.connect(
        os.environ["SUPABASE_DB_URL"],
        sslmode="require",
        connect_timeout=10,
        autocommit=True
    ) as db:
        db.execute("SET statement_timeout = 10000")
        db.execute("""
            INSERT INTO impulse_hunter.live_status
                (bot_id, run_id, saved_at, report)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (bot_id) DO UPDATE
            SET run_id = EXCLUDED.run_id,
                saved_at = EXCLUDED.saved_at,
                report = EXCLUDED.report
            WHERE impulse_hunter.live_status.saved_at
                  < EXCLUDED.saved_at
        """, ("impulse-vps", report["run_id"], stamp, Jsonb(report)))

        row = db.execute("""
            SELECT saved_at, report->>'phase',
                   report->>'trade_enabled'
            FROM impulse_hunter.live_status
            WHERE bot_id = %s
        """, ("impulse-vps",)).fetchone()

        print("PUBLISH VERIFIED", row)

if __name__ == "__main__":
    main()
