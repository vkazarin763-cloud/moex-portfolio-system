from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any


def _json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"__sqlite_type__": "blob", "base64": base64.b64encode(value).decode("ascii")}
    return value


def export_sqlite_database(database: str | Path, output_dir: str | Path) -> dict[str, Any]:
    """Create a deterministic, lossless JSONL export and manifest for migration review."""
    source = Path(database)
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        table_names = [
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        manifest: dict[str, Any] = {"format_version": 2, "source": source.name, "sqlite_schema_version": connection.execute("PRAGMA schema_version").fetchone()[0], "tables": {}}
        for table in table_names:
            quoted = '"' + table.replace('"', '""') + '"'
            columns = connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            primary_key = [row["name"] for row in sorted(columns, key=lambda row: row["pk"]) if row["pk"]]
            schema_row = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            order = ", ".join('"' + name.replace('"', '""') + '"' for name in primary_key) if primary_key else "rowid"
            rows = connection.execute(f"SELECT * FROM {quoted} ORDER BY {order}").fetchall()
            export_path = target / f"{table}.jsonl"
            digest = hashlib.sha256()
            with export_path.open("wb") as stream:
                for row in rows:
                    payload = {key: _json_value(row[key]) for key in row.keys()}
                    line = (json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
                    stream.write(line)
                    digest.update(line)
            foreign_keys = [
                {
                    "id": row["id"], "sequence": row["seq"], "table": row["table"],
                    "from": row["from"], "to": row["to"], "on_update": row["on_update"],
                    "on_delete": row["on_delete"], "match": row["match"],
                }
                for row in connection.execute(f"PRAGMA foreign_key_list({quoted})").fetchall()
            ]
            indexes = []
            for index_row in connection.execute(f"PRAGMA index_list({quoted})").fetchall():
                index_name = index_row["name"]
                quoted_index = '"' + index_name.replace('"', '""') + '"'
                index_columns = [
                    {"sequence": item["seqno"], "column": item["name"], "descending": bool(item["desc"]), "collation": item["coll"]}
                    for item in connection.execute(f"PRAGMA index_xinfo({quoted_index})").fetchall()
                    if item["key"]
                ]
                index_sql_row = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (index_name,)
                ).fetchone()
                indexes.append({
                    "name": index_name, "unique": bool(index_row["unique"]),
                    "origin": index_row["origin"], "partial": bool(index_row["partial"]),
                    "columns": index_columns, "create_sql": index_sql_row["sql"] if index_sql_row else None,
                })
            indexes.sort(key=lambda item: item["name"])
            manifest["tables"][table] = {
                "row_count": len(rows),
                "columns": [{"name": row["name"], "type": row["type"], "notnull": bool(row["notnull"]), "default": row["dflt_value"], "primary_key_order": row["pk"]} for row in columns],
                "foreign_keys": foreign_keys,
                "indexes": indexes,
                "create_sql": schema_row["sql"] if schema_row else None,
                "file": export_path.name,
                "sha256": digest.hexdigest(),
            }
        manifest_path = target / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return manifest
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Export SQLite tables to deterministic JSONL files for Supabase migration audit.")
    parser.add_argument("--database", default="data/signals.sqlite3")
    parser.add_argument("--output", default="migration_export")
    args = parser.parse_args()
    manifest = export_sqlite_database(args.database, args.output)
    total = sum(table["row_count"] for table in manifest["tables"].values())
    print(json.dumps({"tables": len(manifest["tables"]), "rows": total, "manifest": str(Path(args.output) / "manifest.json")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
