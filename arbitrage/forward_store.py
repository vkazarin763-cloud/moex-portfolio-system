"""Atomic delivery, safe to retry the same report. Never log the DSN."""
import json
import os
from pathlib import Path


def save(db, report):
    run = report["run"]
    db.execute("insert into moex_arb.windows(run,report) values (%s,%s::jsonb) "
               "on conflict do nothing", (run, json.dumps(report)))
    prior = db.execute("select report from moex_arb.windows where run=%s", (run,)).fetchone()
    if not prior or prior[0] != report:
        raise ValueError("conflicting report")
    total = 0
    for name, model in report["models"].items():
        for ticket in model["tickets"]:
            db.execute("insert into moex_arb.paper values (%s,%s,%s,%s::jsonb) "
                       "on conflict do nothing", (run, name, ticket["opened_ms"], json.dumps(ticket)))
            total += 1
    if db.execute("select count(*) from moex_arb.paper where run=%s", (run,)).fetchone()[0] != total:
        raise ValueError("ticket count mismatch")


if __name__ == "__main__":
    import psycopg
    try:
        report = json.loads(Path("forward/report.json").read_text())
        with psycopg.connect(os.environ["SUPABASE_DB_URL"], sslmode="require",
                             connect_timeout=15, prepare_threshold=None) as db:
            save(db, report)
        print("Supabase committed", report["run"])
    except Exception as exc:
        print("Storage failure", type(exc).__name__)
        raise SystemExit(1)
