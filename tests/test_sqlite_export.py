import json
import sqlite3

from signal_hub.sqlite_export import export_sqlite_database


def test_export_preserves_rows_and_generates_stable_manifest(tmp_path):
    db_path = tmp_path / "source.sqlite3"
    connection = sqlite3.connect(db_path)
    connection.executescript("""
        CREATE TABLE records (id INTEGER PRIMARY KEY, label TEXT, payload BLOB);
        INSERT INTO records VALUES (2, 'second', X'0102');
        INSERT INTO records VALUES (1, 'first', NULL);
    """)
    connection.commit()
    connection.close()

    output = tmp_path / "export"
    manifest = export_sqlite_database(db_path, output)
    assert manifest["tables"]["records"]["row_count"] == 2
    rows = [json.loads(line) for line in (output / "records.jsonl").read_text().splitlines()]
    assert [row["id"] for row in rows] == [1, 2]
    assert rows[1]["payload"] == {"__sqlite_type__": "blob", "base64": "AQI="}
    assert (output / "manifest.json").exists()


def test_export_does_not_modify_source_database(tmp_path):
    db_path = tmp_path / "source.sqlite3"
    connection = sqlite3.connect(db_path)
    connection.execute("CREATE TABLE records (id INTEGER PRIMARY KEY)")
    connection.execute("INSERT INTO records VALUES (1)")
    connection.commit()
    connection.close()

    export_sqlite_database(db_path, tmp_path / "export")
    check = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    assert check.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 1
    check.close()
