from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any


TABLES = ("signals", "virtual_trades", "agent_token_usage")


def collect_report(connection: Any) -> dict[str, Any]:
    report: dict[str, Any] = {"recorded_at": datetime.now(timezone.utc).isoformat(), "tables": {}, "providers": {}}
    with connection.cursor() as cursor:
        for table in TABLES:
            cursor.execute(f'SELECT count(*) FROM moex."{table}"')
            report["tables"][table] = int(cursor.fetchone()[0])
        cursor.execute("""
            SELECT lower(provider), coalesce(sum(requests), 0),
                   coalesce(sum(usage_missing_requests), 0),
                   coalesce(sum(prompt_tokens), 0),
                   coalesce(sum(completion_tokens), 0),
                   coalesce(sum(total_tokens), 0),
                   min(recorded_at), max(recorded_at)
            FROM moex.agent_token_usage
            GROUP BY lower(provider)
            ORDER BY lower(provider)
        """)
        for row in cursor.fetchall():
            report["providers"][row[0]] = {
                "requests": int(row[1]), "usage_missing_requests": int(row[2]),
                "prompt_tokens": int(row[3]), "completion_tokens": int(row[4]),
                "total_tokens": int(row[5]),
                "first_recorded_at": row[6].isoformat() if row[6] else None,
                "last_recorded_at": row[7].isoformat() if row[7] else None,
            }
    return report


def run_audit() -> dict[str, Any]:
    dsn = os.environ.get("SUPABASE_DB_URL")
    run_key = os.environ.get("GITHUB_RUN_ID")
    if not dsn or not run_key:
        raise RuntimeError("SUPABASE_DB_URL and GITHUB_RUN_ID are required")
    import psycopg
    from psycopg.types.json import Jsonb

    with psycopg.connect(dsn, connect_timeout=15, application_name="moex-token-usage-audit") as connection:
        report = collect_report(connection)
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO moex.infrastructure_audit_runs (run_key, report)
                VALUES (%s, %s)
                ON CONFLICT (run_key) DO UPDATE
                SET recorded_at = now(), report = EXCLUDED.report
            """, (run_key, Jsonb(report)))
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT report FROM moex.infrastructure_audit_runs WHERE run_key = %s
            """, (run_key,))
            stored = cursor.fetchone()
        if not stored:
            raise RuntimeError("Supabase audit snapshot write could not be read back")
        if stored[0] != report:
            # JSONB normalizes object ordering; Python dict equality is order-independent.
            raise RuntimeError("Supabase audit snapshot read-back differs from submitted report")
    return {"status": "verified", "run_key": run_key, **report}


if __name__ == "__main__":
    print(json.dumps(run_audit(), ensure_ascii=False, sort_keys=True, default=str))
