from __future__ import annotations

import argparse
import gzip
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

DB_PATH = Path("data/signals.sqlite3")
ARCHIVE_PATH = Path("data/signals.sqlite3.gz")
MAX_ARCHIVE_BYTES = 95 * 1024 * 1024


def restore_archive(
    db_path: str | Path = DB_PATH,
    archive_path: str | Path = ARCHIVE_PATH,
) -> dict[str, Any]:
    """Restore the compressed signal ledger before a workflow reads or writes it."""
    database = Path(db_path)
    archive = Path(archive_path)
    if database.exists():
        return {"status": "already_restored", "database": str(database)}
    if not archive.is_file():
        raise FileNotFoundError(
            f"Neither signal database nor compressed archive exists: {database}, {archive}"
        )
    database.parent.mkdir(parents=True, exist_ok=True)
    temporary = database.with_name(database.name + ".restore.tmp")
    try:
        with gzip.open(archive, "rb") as source, temporary.open("wb") as target:
            shutil.copyfileobj(source, target, length=1024 * 1024)
        with temporary.open("rb") as restored:
            if restored.read(16) != b"SQLite format 3\\x00":
                raise ValueError("Compressed signal archive is not a valid SQLite database")
        os.replace(temporary, database)
    finally:
        if temporary.exists():
            temporary.unlink()
    return {
        "status": "restored",
        "database": str(database),
        "archive_bytes": archive.stat().st_size,
        "database_bytes": database.stat().st_size,
    }


def persist_archive(
    db_path: str | Path = DB_PATH,
    archive_path: str | Path = ARCHIVE_PATH,
) -> dict[str, Any]:
    """Checkpoint and gzip the signal ledger for storage below GitHub's file limit."""
    database = Path(db_path)
    archive = Path(archive_path)
    if not database.is_file():
        raise FileNotFoundError(f"Signal database does not exist: {database}")
    archive.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.execute("PRAGMA journal_mode=DELETE")
    finally:
        connection.close()

    temporary = archive.with_name(archive.name + ".tmp")
    try:
        with temporary.open("wb") as raw_target:
            with gzip.GzipFile(
                filename="", fileobj=raw_target, mode="wb",
                compresslevel=9, mtime=0,
            ) as compressed:
                with database.open("rb") as source:
                    shutil.copyfileobj(source, compressed, length=1024 * 1024)
        compressed_size = temporary.stat().st_size
        if compressed_size >= MAX_ARCHIVE_BYTES:
            raise RuntimeError(
                f"Compressed signal archive is too large ({compressed_size} bytes); "
                "original database was kept"
            )
        os.replace(temporary, archive)
        database.unlink()
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(database) + suffix)
            if sidecar.exists():
                sidecar.unlink()
    finally:
        if temporary.exists():
            temporary.unlink()

    return {
        "status": "compressed",
        "archive": str(archive),
        "archive_bytes": archive.stat().st_size,
        "database_removed_from_worktree": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Restore or compress the signal SQLite archive")
    parser.add_argument("action", choices=("restore", "persist"))
    args = parser.parse_args()
    result = restore_archive() if args.action == "restore" else persist_archive()
    print(result)


if __name__ == "__main__":
    main()
