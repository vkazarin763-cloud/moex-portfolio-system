from __future__ import annotations
import json
import sqlite3
import tempfile
from pathlib import Path
from typing import Any
from .sqlite_export import export_sqlite_database

def build_audit(database: str | Path = "data/signals.sqlite3") -> dict[str, Any]:
    source = Path(database)
    with tempfile.TemporaryDirectory(prefix="moex-supabase-audit-") as temp:
        manifest = export_sqlite_database(source, temp)
    connection = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        token_usage = {"status": "not_recorded", "providers": {name: {"requests": 0, "usage_missing_requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0} for name in ("groq", "gigachat")}}
        if "agent_token_usage" in tables:
            rows = connection.execute("""
                SELECT provider, SUM(requests), SUM(usage_missing_requests), SUM(prompt_tokens),
                       SUM(completion_tokens), SUM(total_tokens), MIN(recorded_at), MAX(recorded_at)
                FROM agent_token_usage GROUP BY provider
            """).fetchall()
            token_usage["status"] = "recorded"
            for row in rows:
                name = str(row[0]).lower()
                if name in token_usage["providers"]:
                    token_usage["providers"][name] = {
                        "requests": int(row[1] or 0), "usage_missing_requests": int(row[2] or 0),
                        "prompt_tokens": int(row[3] or 0), "completion_tokens": int(row[4] or 0),
                        "total_tokens": int(row[5] or 0), "first_recorded_at": row[6], "last_recorded_at": row[7]
                    }
        return {
            "database": source.name,
            "tables": {name: {"row_count": d["row_count"], "sha256": d["sha256"], "columns": d["columns"], "foreign_keys": d.get("foreign_keys", []), "indexes": d.get("indexes", []), "create_sql": d.get("create_sql")} for name,d in manifest["tables"].items()},
            "table_count": len(manifest["tables"]),
            "total_rows": sum(d["row_count"] for d in manifest["tables"].values()),
            "token_usage": token_usage,
            "note": "Read-only audit. No database or workflow configuration is modified."
        }
    finally:
        connection.close()

if __name__ == "__main__":
    print(json.dumps(build_audit(), ensure_ascii=False, sort_keys=True))
