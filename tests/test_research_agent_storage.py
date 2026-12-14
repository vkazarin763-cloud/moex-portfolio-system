import unittest

from research_agents.storage import (next_scan_offset, rotate_universe, universe_fingerprint, _stoplist_counter_key)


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

    def test_quarantine_status_maps_to_report_counter(self):
        self.assertEqual(_stoplist_counter_key("quarantine"), "quarantined")
        self.assertEqual(_stoplist_counter_key("permanent"), "permanent")

    def test_fingerprint_ignores_catalogue_order(self):
        self.assertEqual(
            universe_fingerprint(self.items),
            universe_fingerprint(list(reversed(self.items))),
        )


if __name__ == "__main__":
    unittest.main()
