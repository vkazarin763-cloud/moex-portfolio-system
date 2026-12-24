import unittest
from decimal import Decimal
from impulse_hunter.ws_quote_adapter import normalize_quote

class QuoteTests(unittest.TestCase):
    def setUp(self):
        self.raw = dict(symbol="SBER@MISX", timestamp="2026-12-24T12:00:00Z", is_data_snapshot=False)
    def parse(self):
        return normalize_quote(self.raw, ["SBER@MISX"])
    def test_partial(self):
        self.raw["volume"] = "123.45"
        self.assertEqual(self.parse()[3], {"volume": Decimal("123.45")})
    def test_snapshot(self):
        self.raw["is_data_snapshot"] = True
        self.assertTrue(self.parse()[2])
    def test_decimal_wrapper(self):
        self.raw["last"] = {"value":"123.45"}
        self.assertEqual(self.parse()[3]["last"], Decimal("123.45"))
    def test_invalid_decimal(self):
        for v in ("NaN", "Infinity", "-1", 1.2):
            self.raw["last"] = v
            with self.assertRaises(ValueError):
                self.parse()
    def test_unknown_symbol(self):
        self.raw["symbol"] = "UNKNOWN"
        with self.assertRaises(ValueError):
            self.parse()
    def test_naive_timestamp(self):
        self.raw["timestamp"] = "2026-12-24T12:00:00"
        with self.assertRaises(ValueError):
            self.parse()
    def test_conflicting_snapshot(self):
        self.raw["isDataSnapshot"] = True
        with self.assertRaises(ValueError):
            self.parse()
    def test_missing_snapshot(self):
        del self.raw["is_data_snapshot"]
        self.assertFalse(self.parse()[2])
    def test_explicit_invalid_snapshot(self):
        self.raw["is_data_snapshot"] = None
        with self.assertRaises(ValueError):
            self.parse()
