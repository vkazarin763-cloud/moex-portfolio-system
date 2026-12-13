"""Persist the read-only provider identity audit report in Supabase.

The audit itself continues to read the existing SQLite archive in read-only mode.
Only its aggregate JSON report is written to Supabase; no source rows are copied.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

REPORT_PATH = Path("provider-identity-impact-audit.json")


def main() -> None:
    run_key = os.environ.get("GITHUB_RUN_ID")
    database_url = os.environ.get("SUPABASE_DB_URL")
    if not run_key or not database_url:
        raise SystemExit("GITHUB_RUN_ID and SUPABASE_DB_URL are required")

    subprocess.run(
        [sys.executable, "scripts/audit_provider_identity.py"],
        check=True,
    )
    report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or not report.get("generated_at_utc"):
        raise SystemExit("Provider identity audit report is invalid")

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL search_path TO moex, public")
            cur.execute(
                """
                INSERT INTO provider_identity_audit_runs (run_key, report)
                VALUES (%s, %s)
                ON CONFLICT (run_key) DO UPDATE
                SET recorded_at = now(), report = EXCLUDED.report
                """,
                (run_key, Jsonb(report)),
            )
            cur.execute(
                "SELECT report FROM provider_identity_audit_runs WHERE run_key = %s",
                (run_key,),
            )
            row = cur.fetchone()
            if row is None or row[0] != report:
                raise RuntimeError("Supabase provider identity report read-back mismatch")

    print(json.dumps({
        "status": "verified",
        "run_key": run_key,
        "totals": report.get("totals", {}),
        "schema": report.get("schema", {}),
        "windows": sorted(report.get("windows", {}).keys()),
        "supabase_write_verified": True,
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
