import json
import sqlite3
import unittest

from signal_hub.supabase_import import build_dry_run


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


if __name__ == "__main__":
    unittest.main()
