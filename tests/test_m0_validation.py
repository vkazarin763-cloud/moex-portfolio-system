import unittest

from scripts.m0_public_data_smoke import table_rows, valid_candles


class M0ValidationTests(unittest.TestCase):
    def test_table_rows_maps_columns(self):
        payload = {"candles": {"columns": ["begin", "close"], "data": [["2026-11-01", 100.0]]}}
        self.assertEqual(table_rows(payload, "candles"), [{"begin": "2026-11-01", "close": 100.0}])

    def test_valid_ohlcv(self):
        rows = [{"open": 10, "high": 12, "low": 9, "close": 11, "volume": 100}]
        self.assertEqual(valid_candles(rows), (True, "1 valid candles"))

    def test_rejects_invalid_ohlc(self):
        rows = [{"open": 10, "high": 9, "low": 8, "close": 11, "volume": 100}]
        ok, reason = valid_candles(rows)
        self.assertFalse(ok)
        self.assertEqual(reason, "inconsistent OHLC range")

    def test_rejects_negative_volume(self):
        rows = [{"open": 10, "high": 12, "low": 9, "close": 11, "volume": -1}]
        ok, reason = valid_candles(rows)
        self.assertFalse(ok)
        self.assertEqual(reason, "negative volume")


if __name__ == "__main__":
    unittest.main()
