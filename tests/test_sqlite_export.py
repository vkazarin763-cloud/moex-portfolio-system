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


def test_manifest_captures_foreign_keys_and_index_definitions(tmp_path):
    db_path = tmp_path / "schema.sqlite3"
    connection = sqlite3.connect(db_path)
    connection.executescript("""
        PRAGMA foreign_keys = ON;
        CREATE TABLE parent (id INTEGER PRIMARY KEY);
        CREATE TABLE child (
            id INTEGER PRIMARY KEY,
            parent_id INTEGER NOT NULL REFERENCES parent(id) ON DELETE CASCADE,
            label TEXT
        );
        CREATE UNIQUE INDEX child_label_unique ON child(label) WHERE label IS NOT NULL;
    """)
    connection.commit()
    connection.close()

    manifest = export_sqlite_database(db_path, tmp_path / "export")
    child = manifest["tables"]["child"]
    assert child["foreign_keys"] == [{
        "id": 0, "sequence": 0, "table": "parent", "from": "parent_id",
        "to": "id", "on_update": "NO ACTION", "on_delete": "CASCADE", "match": "NONE",
    }]
    unique_index = next(item for item in child["indexes"] if item["name"] == "child_label_unique")
    assert unique_index["unique"] is True
    assert unique_index["partial"] is True
    assert unique_index["columns"][0]["column"] == "label"
    assert "WHERE label IS NOT NULL" in unique_index["create_sql"]
    assert manifest["format_version"] == 2
    assert isinstance(manifest["sqlite_schema_version"], int)
