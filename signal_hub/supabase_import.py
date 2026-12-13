from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sqlite3
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

SCHEMA = "moex"
BATCH_SIZE = 500


def _canonical(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"__sqlite_type__": "blob", "base64": base64.b64encode(value).decode("ascii")}
    return value


def _dump(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _source_metadata(connection: sqlite3.Connection) -> tuple[dict[str, Any], list[str]]:
    connection.row_factory = sqlite3.Row
    names = [row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )]
    metadata: dict[str, Any] = {}
    dependencies: dict[str, set[str]] = {name: set() for name in names}
    for table in names:
        quoted = _quote(table)
        columns = connection.execute(f"PRAGMA table_info({quoted})").fetchall()
        pk = [row["name"] for row in sorted(columns, key=lambda row: row["pk"]) if row["pk"]]
        if not pk:
            raise ValueError(f"{table}: table without primary key; refusing migration")
        fks = connection.execute(f"PRAGMA foreign_key_list({quoted})").fetchall()
        foreign_keys = []
        for fk in fks:
            parent = fk["table"]
            if parent not in dependencies:
                raise ValueError(f"{table}: foreign key points outside exported tables: {parent}")
            dependencies[table].add(parent)
            foreign_keys.append({
                "from": fk["from"], "table": parent, "to": fk["to"],
                "on_update": fk["on_update"], "on_delete": fk["on_delete"],
            })
        metadata[table] = {
            "columns": [row["name"] for row in columns],
            "primary_key": pk,
            "foreign_keys": foreign_keys,
        }

    # Parent tables must be inserted before their children.
    indegree = {table: len(parents) for table, parents in dependencies.items()}
    children: dict[str, set[str]] = defaultdict(set)
    for child, parents in dependencies.items():
        for parent in parents:
            children[parent].add(child)
    ready = deque(sorted(table for table, degree in indegree.items() if degree == 0))
    order = []
    while ready:
        parent = ready.popleft()
        order.append(parent)
        for child in sorted(children[parent]):
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if len(order) != len(names):
        raise ValueError("Foreign-key cycle detected; refusing automatic import")
    return metadata, order


def _table_snapshot(connection: sqlite3.Connection, table: str, meta: dict[str, Any]) -> dict[str, Any]:
    columns = meta["columns"]
    order = ", ".join(_quote(name) for name in meta["primary_key"])
    query = f"SELECT * FROM {_quote(table)} ORDER BY {order}"
    digest = hashlib.sha256()
    count = 0
    for row in connection.execute(query):
        payload = {key: _canonical(row[key]) for key in columns}
        digest.update(_dump(payload))
        count += 1
    return {"rows": count, "sha256": digest.hexdigest()}


def build_dry_run(database: str | Path = "data/signals.sqlite3") -> dict[str, Any]:
    source = Path(database)
    if not source.is_file():
        raise FileNotFoundError(f"SQLite source database not found: {source}")
    connection = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    try:
        metadata, order = _source_metadata(connection)
        snapshots = {table: _table_snapshot(connection, table, metadata[table]) for table in sorted(metadata)}
        return {
            "mode": "dry-run",
            "source": source.name,
            "schema": SCHEMA,
            "table_count": len(metadata),
            "total_rows": sum(item["rows"] for item in snapshots.values()),
            "insert_order": order,
            "tables": {
                table: {**metadata[table], **snapshots[table]}
                for table in sorted(metadata)
            },
            "database_write_performed": False,
            "note": "Local preflight only. No Supabase connection and no destination writes."
        }
    finally:
        connection.close()


def _verify_destination(cursor: Any, metadata: dict[str, Any]) -> None:
    for table, expected in metadata.items():
        cursor.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
            (SCHEMA, table),
        )
        actual_columns = [row[0] for row in cursor.fetchall()]
        if actual_columns != expected["columns"]:
            raise ValueError(f"{table}: destination columns differ; expected {expected['columns']}, got {actual_columns}")
        cursor.execute(
            "SELECT kcu.column_name FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu "
            "ON tc.constraint_name=kcu.constraint_name AND tc.table_schema=kcu.table_schema "
            "WHERE tc.table_schema=%s AND tc.table_name=%s AND tc.constraint_type='PRIMARY KEY' "
            "ORDER BY kcu.ordinal_position",
            (SCHEMA, table),
        )
        actual_pk = [row[0] for row in cursor.fetchall()]
        if actual_pk != expected["primary_key"]:
            raise ValueError(f"{table}: destination primary key differs; expected {expected['primary_key']}, got {actual_pk}")
        cursor.execute(f"SELECT count(*) FROM {SCHEMA}.{_quote(table)}")
        count = cursor.fetchone()[0]
        if count:
            raise ValueError(f"{table}: destination is not empty ({count} rows); refusing import")


def apply_import(database: str | Path = "data/signals.sqlite3") -> dict[str, Any]:
    dsn = os.environ.get("SUPABASE_DB_URL")
    if not dsn:
        raise RuntimeError("SUPABASE_DB_URL is required only for explicit --apply mode")
    try:
        import psycopg
        from psycopg import sql
    except ImportError as exc:
        raise RuntimeError("psycopg is required for --apply mode") from exc

    source = Path(database)
    source_conn = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    source_conn.row_factory = sqlite3.Row
    try:
        metadata, order = _source_metadata(source_conn)
        result = build_dry_run(source)
        imported: dict[str, int] = {}
        with psycopg.connect(dsn, connect_timeout=15) as target:
            with target.cursor() as cursor:
                cursor.execute("SET LOCAL search_path TO moex, public")
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext('moex_sqlite_initial_import_v1'))")
                _verify_destination(cursor, metadata)
                for table in order:
                    columns = metadata[table]["columns"]
                    insert = sql.SQL("INSERT INTO {}.{} ({}) VALUES ({})").format(
                        sql.Identifier(SCHEMA), sql.Identifier(table),
                        sql.SQL(", ").join(map(sql.Identifier, columns)),
                        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                    )
                    select = f"SELECT * FROM {_quote(table)} ORDER BY " + ", ".join(_quote(k) for k in metadata[table]["primary_key"])
                    batch = []
                    for row in source_conn.execute(select):
                        batch.append(tuple(row[column] for column in columns))
                        if len(batch) >= BATCH_SIZE:
                            cursor.executemany(insert, batch)
                            batch.clear()
                    if batch:
                        cursor.executemany(insert, batch)
                    cursor.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(SCHEMA), sql.Identifier(table)))
                    actual_count = cursor.fetchone()[0]
                    expected_count = result["tables"][table]["rows"]
                    if actual_count != expected_count:
                        raise ValueError(f"{table}: imported row count {actual_count} != source {expected_count}")
                    imported[table] = actual_count

                # Explicitly imported identity values do not advance their sequences.
                cursor.execute(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema=%s AND is_identity='YES'",
                    (SCHEMA,),
                )
                for table, column in cursor.fetchall():
                    cursor.execute(
                        sql.SQL("SELECT pg_get_serial_sequence(%s, %s)").format(),
                        (f"{SCHEMA}.{table}", column),
                    )
                    sequence = cursor.fetchone()[0]
                    if sequence:
                        cursor.execute(
                            sql.SQL("SELECT setval(%s::regclass, GREATEST(COALESCE((SELECT MAX({}) FROM {}.{}), 1), 1), "
                                    "EXISTS (SELECT 1 FROM {}.{}))").format(
                                sql.Identifier(column), sql.Identifier(SCHEMA), sql.Identifier(table),
                                sql.Identifier(SCHEMA), sql.Identifier(table),
                            ),
                            (sequence,),
                        )
        return {
            "mode": "applied",
            "table_count": len(imported),
            "total_rows": sum(imported.values()),
            "imported_rows": imported,
            "transaction": "committed",
        }
    finally:
        source_conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Fail-closed initial SQLite to Supabase import.")
    parser.add_argument("--database", default="data/signals.sqlite3")
    parser.add_argument("--apply", action="store_true", help="Write once to an empty Supabase schema; requires SUPABASE_DB_URL.")
    args = parser.parse_args()
    report = apply_import(args.database) if args.apply else build_dry_run(args.database)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
