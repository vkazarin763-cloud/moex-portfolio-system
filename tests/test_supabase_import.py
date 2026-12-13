import json
import sqlite3
import unittest
from datetime import datetime, timezone

from signal_hub.supabase_import import (
    _canonical_import_value,
    _convert_value,
    _column_type_map,
    _destination_order_by,
    build_dry_run,
)


class SupabaseImportPreflightTests(unittest.TestCase):
    def test_dry_run_reports_deterministic_counts_and_parent_first_order(self):
        with self.subTest("parent-first and stable report"):
            import tempfile
            from pathlib import Path
            with tempfile.TemporaryDirectory() as temp:
                db = Path(temp) / "source.sqlite3"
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
                self.assertEqual(first["mode"], "dry-run")
                self.assertFalse(first["database_write_performed"])
                self.assertEqual(first["total_rows"], 2)
                self.assertLess(first["insert_order"].index("parent"), first["insert_order"].index("child"))
                self.assertEqual(first["tables"], second["tables"])

    def test_dry_run_refuses_table_without_primary_key(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "source.sqlite3"
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE unsafe (value TEXT)")
            con.commit()
            con.close()
            with self.assertRaisesRegex(ValueError, "without primary key"):
                build_dry_run(db)

    def test_dry_run_refuses_foreign_key_cycles(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "source.sqlite3"
            con = sqlite3.connect(db)
            con.executescript("""
                PRAGMA foreign_keys=ON;
                CREATE TABLE left_side (id TEXT PRIMARY KEY, right_id TEXT REFERENCES right_side(id));
                CREATE TABLE right_side (id TEXT PRIMARY KEY, left_id TEXT REFERENCES left_side(id));
            """)
            con.commit()
            con.close()
            with self.assertRaisesRegex(ValueError, "cycle"):
                build_dry_run(db)

    def test_sqlite_integer_flags_are_converted_to_postgres_boolean(self):
        self.assertIs(_convert_value(0, "boolean", "flags", "enabled"), False)
        self.assertIs(_convert_value(1, "boolean", "flags", "enabled"), True)
        with self.assertRaisesRegex(ValueError, "expected SQLite boolean"):
            _convert_value(2, "boolean", "flags", "enabled")

    def test_timestamptz_conversion_requires_explicit_timezone(self):
        converted = _convert_value(
            "2026-12-13T10:30:00+03:00", "timestamp with time zone", "events", "created_at"
        )
        self.assertEqual(converted, datetime(2026, 12, 13, 7, 30, tzinfo=timezone.utc))
        with self.assertRaisesRegex(ValueError, "no timezone"):
            _convert_value("2026-12-13T10:30:00", "timestamp with time zone", "events", "created_at")

    def test_date_and_numeric_conversion(self):
        from datetime import date
        self.assertEqual(_convert_value("2026-12-13", "date", "ideas", "expires"), date(2026, 12, 13))
        self.assertEqual(_convert_value(12, "double precision", "prices", "value"), 12.0)

    def test_readback_hash_normalizes_timezone_equivalently(self):
        source = datetime.fromisoformat("2026-12-13T10:30:00+03:00")
        destination = datetime(2026, 12, 13, 7, 30, tzinfo=timezone.utc)
        self.assertEqual(_canonical_import_value(source), _canonical_import_value(destination))

    def test_destination_column_order_is_not_significant(self):
        expected = ["canonical_signal_id", "source", "source_url", "first_seen_at"]
        actual = [
            ("canonical_signal_id", "text"),
            ("first_seen_at", "timestamp with time zone"),
            ("source", "text"),
            ("source_url", "text"),
        ]
        self.assertEqual(
            _column_type_map("signal_observations", expected, actual),
            {
                "canonical_signal_id": "text",
                "source": "text",
                "source_url": "text",
                "first_seen_at": "timestamp with time zone",
            },
        )

    def test_destination_column_validation_rejects_missing_and_extra_columns(self):
        with self.assertRaisesRegex(ValueError, "destination columns differ"):
            _column_type_map("signals", ["id", "source"], [("id", "text"), ("other", "text")])


    def test_destination_text_primary_key_uses_binary_compatible_collation(self):
        self.assertEqual(
            _destination_order_by(["signal_id"], {"signal_id": "text"}),
            '"signal_id" COLLATE "C"',
        )

    def test_destination_numeric_primary_key_keeps_native_ordering(self):
        self.assertEqual(
            _destination_order_by(["id"], {"id": "bigint"}),
            '"id"',
        )


if __name__ == "__main__":
    unittest.main()
