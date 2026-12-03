import tempfile
import unittest
from datetime import date
from pathlib import Path

from scripts.multi_timeframe_store import incremental_start, merge_candles, read_store, write_store


class IncrementalStoreTests(unittest.TestCase):
    def row(self, stamp, close):
        return {"begin": stamp, "open": 10, "high": 12, "low": 9,
                "close": close, "volume": 100}

    def test_merge_deduplicates_and_incoming_correction_wins(self):
        rows = merge_candles(
            [self.row("2026-01-01 10:00:00", 10), self.row("2026-01-01 11:00:00", 11)],
            [self.row("2026-01-01 11:00:00", 99), self.row("2026-01-01 12:00:00", 12)],
        )
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]["close"], 99)
        self.assertEqual([r["begin"] for r in rows], sorted(r["begin"] for r in rows))

    def test_empty_store_uses_backfill_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(
                incremental_start(Path(tmp) / "missing.csv", 365, 10, date(2026, 12, 3)),
                "2025-12-03",
            )

    def test_existing_store_fetches_only_overlap(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.csv"
            write_store(path, [self.row("2026-11-29 10:00:00", 10)])
            self.assertEqual(
                incremental_start(path, 365, 10, date(2026, 12, 3)),
                "2026-11-19",
            )
            self.assertEqual(len(read_store(path)), 1)


if __name__ == "__main__":
    unittest.main()
