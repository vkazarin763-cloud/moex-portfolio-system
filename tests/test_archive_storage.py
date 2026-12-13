import sqlite3
import tempfile
import unittest
from pathlib import Path

from signal_hub.archive_storage import persist_archive, restore_archive


class ArchiveStorageTests(unittest.TestCase):
    def test_compress_and_restore_preserves_sqlite_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "signals.sqlite3"
            archive = root / "signals.sqlite3.gz"
            connection = sqlite3.connect(database)
            connection.execute("CREATE TABLE signals (signal_id TEXT PRIMARY KEY, raw_text TEXT)")
            connection.execute("INSERT INTO signals VALUES (?, ?)", ("s1", "MOEX signal"))
            connection.commit()
            connection.close()

            result = persist_archive(database, archive)
            self.assertEqual(result["status"], "compressed")
            self.assertTrue(archive.is_file())
            self.assertFalse(database.exists())

            restored = restore_archive(database, archive)
            self.assertEqual(restored["status"], "restored")
            connection = sqlite3.connect(database)
            row = connection.execute("SELECT signal_id, raw_text FROM signals").fetchone()
            connection.close()
            self.assertEqual(row, ("s1", "MOEX signal"))

    def test_restore_fails_closed_when_both_files_are_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "signals.sqlite3"
            archive = Path(directory) / "signals.sqlite3.gz"
            with self.assertRaises(FileNotFoundError):
                restore_archive(database, archive)

    def test_restore_is_idempotent_when_database_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "signals.sqlite3"
            archive = Path(directory) / "signals.sqlite3.gz"
            connection = sqlite3.connect(database)
            connection.execute("CREATE TABLE sample (value INTEGER)")
            connection.close()
            self.assertEqual(
                restore_archive(database, archive)["status"], "already_restored"
            )


if __name__ == "__main__":
    unittest.main()
