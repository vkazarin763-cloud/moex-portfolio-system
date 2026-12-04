import unittest

from scripts.news_intraday_probe import iso_utc, unwrap_number
from datetime import datetime, timezone


class ProbeHelpersTest(unittest.TestCase):
    def test_iso_utc(self):
        value = datetime(2026, 12, 4, 12, 30, tzinfo=timezone.utc)
        self.assertEqual(iso_utc(value), "2026-12-04T12:30:00Z")

    def test_unwrap_number(self):
        self.assertEqual(unwrap_number({"value": "12.5"}), 12.5)
        self.assertEqual(unwrap_number("7"), 7.0)
        self.assertIsNone(unwrap_number(None))
        self.assertIsNone(unwrap_number("bad"))


if __name__ == "__main__":
    unittest.main()
