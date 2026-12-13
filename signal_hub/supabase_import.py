from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sqlite3
from collections import defaultdict, deque
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

SCHEMA = "moex"
BATCH_SIZE = 500


def _canonical(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"__sqlite_type__": "blob", "base64": base64.b64encode(value).decode("ascii")}
    return value


def _canonical_import_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"__type__": "bytea", "base64": base64.b64encode(value).decode("ascii")}
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("Naive datetime cannot be hash-verified as timestamptz")
        return {"__type__": "timestamptz", "value": value.astimezone(timezone.utc).isoformat()}
    if isinstance(value, date):
        return {"__type__": "date", "value": value.isoformat()}
    if isinstance(value, Decimal):
        return {"__type__": "numeric", "value": str(value)}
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


def _convert_value(value: Any, data_type: str, table: str, column: str) -> Any:
    if value is None:
        return None
    label = f"{table}.{column}"
    if data_type == "timestamp with time zone":
        try:
            parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label}: invalid timestamptz value {value!r}") from exc
        if parsed.tzinfo is None:
            raise ValueError(f"{label}: timestamp has no timezone; refusing ambiguous conversion")
        return parsed.astimezone(timezone.utc)
    if data_type == "date":
        try:
            return value if isinstance(value, date) and not isinstance(value, datetime) else date.fromisoformat(str(value))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label}: invalid date value {value!r}") from exc
    if data_type == "boolean":
        if value in (0, 1, False, True):
            return bool(value)
        raise ValueError(f"{label}: expected SQLite boolean 0/1, got {value!r}")
    if data_type in ("smallint", "integer", "bigint"):
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        raise ValueError(f"{label}: expected integer, got {type(value).__name__}")
    if data_type in ("real", "double precision"):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        raise ValueError(f"{label}: expected numeric value, got {type(value).__name__}")
    if data_type in ("text", "character varying", "character"):
        if isinstance(value, str):
            return value
        raise ValueError(f"{label}: expected text, got {type(value).__name__}")
    if data_type == "bytea":
        if isinstance(value, bytes):
            return value
        raise ValueError(f"{label}: expected BLOB/bytes, got {type(value).__name__}")
    raise ValueError(f"{label}: unsupported destination type {data_type!r}; refusing import")


def _column_type_map(table: str, expected_columns: list[str], actual_rows: list[tuple[Any, ...]]) -> dict[str, str]:
    actual_columns = [row[0] for row in actual_rows]
    missing = sorted(set(expected_columns) - set(actual_columns))
    extra = sorted(set(actual_columns) - set(expected_columns))
    if missing or extra or len(actual_columns) != len(expected_columns):
        raise ValueError(f"{table}: destination columns differ; missing={missing}, extra={extra}")
    # PostgreSQL column ordinal order is not semantically significant.
    return {row[0]: row[1] for row in actual_rows}


def _verify_destination(cursor: Any, metadata: dict[str, Any]) -> dict[str, dict[str, str]]:
    column_types: dict[str, dict[str, str]] = {}
    for table, expected in metadata.items():
        cursor.execute(
            "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
            "WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
            (SCHEMA, table),
        )
        actual = cursor.fetchall()
        # Inserts and read-back hashes address columns by explicit names.
        column_types[table] = _column_type_map(table, expected["columns"], actual)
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
    return column_types


def _source_import_hash(
    source_conn: sqlite3.Connection,
    table: str,
    metadata: dict[str, Any],
    column_types: dict[str, str],
) -> str:
    columns = metadata["columns"]
    order = ", ".join(_quote(name) for name in metadata["primary_key"])
    digest = hashlib.sha256()
    for row in source_conn.execute(f"SELECT * FROM {_quote(table)} ORDER BY {order}"):
        payload = {
            column: _canonical_import_value(_convert_value(row[column], column_types[column], table, column))
            for column in columns
        }
        digest.update(_dump(payload))
    return digest.hexdigest()


def _destination_order_by(primary_key: list[str], column_types: dict[str, str]) -> str:
    # SQLite's default text-key ordering is bytewise (BINARY). PostgreSQL's
    # database collation may differ, so use C collation for text keys only.
    parts = []
    for name in primary_key:
        quoted = _quote(name)
        if column_types[name] in ("text", "character varying", "character"):
            quoted += ' COLLATE "C"'
        parts.append(quoted)
    return ", ".join(parts)


def _first_row_mismatch(source_conn: sqlite3.Connection, cursor: Any, table: str, metadata: dict[str, Any], column_types: dict[str, str]) -> dict[str, Any] | None:
    columns = metadata["columns"]
    pk_columns = metadata["primary_key"]
    source_order = ", ".join(_quote(name) for name in pk_columns)
    destination_order = _destination_order_by(pk_columns, column_types)
    cursor.execute(f"SELECT {', '.join(_quote(name) for name in columns)} FROM {SCHEMA}.{_quote(table)} ORDER BY {destination_order}")
    source_rows = source_conn.execute(f"SELECT {', '.join(_quote(name) for name in columns)} FROM {_quote(table)} ORDER BY {source_order}")
    for source_row, destination_row in zip(source_rows, cursor):
        left = {name: _canonical_import_value(_convert_value(source_row[name], column_types[name], table, name)) for name in columns}
        right = {name: _canonical_import_value(destination_row[i]) for i, name in enumerate(columns)}
        differing = [name for name in columns if left[name] != right[name]]
        if differing:
            key_hash = hashlib.sha256(_dump({name: left[name] for name in pk_columns})).hexdigest()
            float_details = {}
            for name in differing:
                source_value = source_row[name]
                destination_value = destination_row[columns.index(name)]
                if isinstance(source_value, float) and isinstance(destination_value, float):
                    float_details[name] = {
                        "source_hex": source_value.hex(),
                        "destination_hex": destination_value.hex(),
                        "absolute_delta": format(abs(source_value - destination_value), ".17g"),
                        "source_is_finite": __import__("math").isfinite(source_value),
                        "destination_is_finite": __import__("math").isfinite(destination_value),
                    }
            return {"row_key_sha256": key_hash, "differing_columns": differing, "source_types": {name: type(source_row[name]).__name__ for name in differing}, "destination_types": {name: type(destination_row[columns.index(name)]).__name__ for name in differing}, "source_value_sha256": {name: hashlib.sha256(_dump(left[name])).hexdigest() for name in differing}, "destination_value_sha256": {name: hashlib.sha256(_dump(right[name])).hexdigest() for name in differing}, "float_details": float_details}
    return None

def _destination_import_hash(
    cursor: Any, table: str, metadata: dict[str, Any], column_types: dict[str, str]
) -> str:
    columns = metadata["columns"]
    order = _destination_order_by(metadata["primary_key"], column_types)
    cursor.execute(
        f"SELECT {', '.join(_quote(name) for name in columns)} "
        f"FROM {SCHEMA}.{_quote(table)} ORDER BY {order}"
    )
    digest = hashlib.sha256()
    for row in cursor.fetchall():
        payload = {column: _canonical_import_value(row[index]) for index, column in enumerate(columns)}
        digest.update(_dump(payload))
    return digest.hexdigest()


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
        verified_hashes: dict[str, str] = {}
        with psycopg.connect(dsn, connect_timeout=15) as target:
            with target.cursor() as cursor:
                cursor.execute("SET LOCAL search_path TO moex, public")
                # Preserve full IEEE-754 precision in PostgreSQL float text output
                # used by psycopg read-back hashing (avoid rounded decimal output).
                cursor.execute("SET LOCAL extra_float_digits = 3")
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext('moex_sqlite_initial_import_v1'))")
                column_types = _verify_destination(cursor, metadata)
                source_hashes = {
                    table: _source_import_hash(source_conn, table, metadata[table], column_types[table])
                    for table in metadata
                }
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
                        batch.append(tuple(
                            _convert_value(row[column], column_types[table][column], table, column)
                            for column in columns
                        ))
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
                    actual_hash = _destination_import_hash(cursor, table, metadata[table], column_types[table])
                    if actual_hash != source_hashes[table]:
                        mismatch = _first_row_mismatch(source_conn, cursor, table, metadata[table], column_types[table])
                        raise ValueError(f"{table}: destination SHA-256 differs after import; first_row_mismatch={json.dumps(mismatch, sort_keys=True)}; rolling back transaction")
                    imported[table] = actual_count
                    verified_hashes[table] = actual_hash

                cursor.execute(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema=%s AND is_identity='YES'",
                    (SCHEMA,),
                )
                for table, column in cursor.fetchall():
                    cursor.execute(
                        "SELECT pg_get_serial_sequence(%s, %s)",
                        (f"{SCHEMA}.{table}", column),
                    )
                    sequence = cursor.fetchone()[0]
                    if sequence:
                        cursor.execute(
                            sql.SQL(
                                "SELECT setval(%s::regclass, "
                                "GREATEST(COALESCE((SELECT MAX({}) FROM {}.{}), 1), 1), "
                                "EXISTS (SELECT 1 FROM {}.{}))"
                            ).format(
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
            "verified_sha256": verified_hashes,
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
