import unittest

from research_agents.storage import (next_scan_offset, rotate_universe, universe_fingerprint, persist_instrument_stoplist)


class _FakeCursor:
    def __init__(self):
        self.rowcount = 0
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def execute(self, query, params=None):
        pass
    def fetchone(self):
        return None


class _FakeConnection:
    class _Transaction:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
    def __init__(self):
        self.fake_cursor = _FakeCursor()
    def transaction(self):
        return self._Transaction()
    def cursor(self):
        return self.fake_cursor


class ResearchStorageHelpersTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            {"symbol": "AAA@MISX", "instrument_type": "stock"},
            {"symbol": "BBB@MISX", "instrument_type": "stock"},
            {"symbol": "CCZ6@RTSX", "instrument_type": "future"},
        ]

    def test_rotation_starts_at_saved_offset(self):
        self.assertEqual(
            [item["symbol"] for item in rotate_universe(self.items, 2)],
            ["CCZ6@RTSX", "AAA@MISX", "BBB@MISX"],
        )

    def test_offset_advances_by_processed_count(self):
        self.assertEqual(next_scan_offset(2, 2, 3), 1)
        self.assertEqual(next_scan_offset(0, 7, 3), 1)
        self.assertEqual(next_scan_offset(0, 0, 0), 0)

    def test_quarantine_status_is_counted_under_public_counter_name(self):
        connection = _FakeConnection()
        result = persist_instrument_stoplist(
            connection, 123,
            [{
                "symbol": "AAA@MISX",
                "instrument_type": "stock",
                "reason": "quote_unavailable",
                "permanent_eligible": False,
            }],
            [],
        )
        self.assertEqual(result, {"quarantined": 1, "permanent": 0, "recovered": 0})

    def test_fingerprint_ignores_catalogue_order(self):
        self.assertEqual(
            universe_fingerprint(self.items),
            universe_fingerprint(list(reversed(self.items))),
        )


if __name__ == "__main__":
    unittest.main()
