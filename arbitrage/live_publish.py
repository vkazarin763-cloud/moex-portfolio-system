"""Publish latest monitoring snapshot independently of market capture."""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path

SQL = """
INSERT INTO moex_arb.live_status AS current_status (bot_id, saved_at, report)
VALUES (%s, %s, %s)
ON CONFLICT (bot_id) DO UPDATE
SET saved_at = EXCLUDED.saved_at, report = EXCLUDED.report
WHERE current_status.saved_at < EXCLUDED.saved_at
"""


def load_snapshot(path):
    report = json.loads(path.read_text())
    if report.get("version") != 1 or report.get("trade_enabled") is not False:
        raise ValueError("invalid paper-only snapshot")
    stamp = datetime.fromisoformat(report["saved_at"])
    if stamp.utcoffset() is None:
        raise ValueError("timezone required")
    return stamp, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    path = args.root / "live-status.json"
    if not path.exists():
        return
    import psycopg
    from psycopg.types.json import Jsonb
    stamp, report = load_snapshot(path)
    with psycopg.connect(os.environ["SUPABASE_DB_URL"], connect_timeout=10,
                         autocommit=True, prepare_threshold=None) as db:
        db.execute("SET statement_timeout = 10000")
        db.execute("SET lock_timeout = 5000")
        db.execute(SQL, ("arbitrage-vps", stamp, Jsonb(report)))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("LIVE PUBLISH FAILED", type(exc).__name__, flush=True)
        raise SystemExit(1)
