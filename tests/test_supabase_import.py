import json
import sqlite3

import pytest

from signal_hub.supabase_import import build_dry_run


def test_dry_run_reports_deterministic_counts_and_parent_first_order(tmp_path):
    db = tmp_path / "source.sqlite3"
    con = sqlite3.connect(db)
    con.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE parent (id TEXT PRIMARY KEY, label TEXT);
        CREATE TABLE child (id TEXT PRIMARY KEY, parent_id TEXT REFERENCES parent(id));
        INSERT INTO parent VALUES ('p1', 'parent');
        INSERT INTO child VALUES ('c1', 'p1');
    """)
    con.commit()
    con.close()

    first = build_dry_run(db)
    second = build_dry_run(db)
    assert first["mode"] == "dry-run"
    assert first["database_write_performed"] is False
    assert first["total_rows"] == 2
    assert first["insert_order"].index("parent") < first["insert_order"].index("child")
    assert first["tables"] == second["tables"]


def test_dry_run_refuses_table_without_primary_key(tmp_path):
    db = tmp_path / "source.sqlite3"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE unsafe (value TEXT)")
    con.commit()
    con.close()
    with pytest.raises(ValueError, match="without primary key"):
        build_dry_run(db)


def test_dry_run_refuses_foreign_key_cycles(tmp_path):
    db = tmp_path / "source.sqlite3"
    con = sqlite3.connect(db)
    con.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE left_side (id TEXT PRIMARY KEY, right_id TEXT REFERENCES right_side(id));
        CREATE TABLE right_side (id TEXT PRIMARY KEY, left_id TEXT REFERENCES left_side(id));
    """)
    con.commit()
    con.close()
    with pytest.raises(ValueError, match="cycle"):
        build_dry_run(db)
