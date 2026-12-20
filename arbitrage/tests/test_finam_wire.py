import unittest
from decimal import Decimal
from arbitrage.finam_wire import normalize_book
from arbitrage.market_data import OrderBookState

STAMP = "2026-12-20T12:00:00Z"


def row(side, price, size, action=None):
    value = {"price": {"value": price}, side: {"value": size}, "timestamp": STAMP}
    if action is not None:
        value["action"] = action
    return value


class WireTests(unittest.TestCase):
    def test_snapshot_and_numeric_delta(self):
        state = OrderBookState("SBER@MISX", Decimal("1"))
        state.apply(normalize_book({"symbol": "SBER@MISX", "isDataSnapshot": True,
                                    "rows": [row("buySize", "300", "20", 2),
                                             row("sellSize", "301", "30")]}))
        self.assertEqual(state.best().bid_lots, 20)
        state.apply(normalize_book({"symbol": "SBER@MISX",
                                    "rows": [row("buySize", "300", "25", 3)]}))
        self.assertEqual(state.best().bid_lots, 25)

    def test_snake_case(self):
        normalized = normalize_book({"symbol": "SBER@MISX", "is_data_snapshot": True,
                                     "rows": [row("sell_size", "301", "30", "ACTION_ADD")]})
        self.assertTrue(normalized["is_data_snapshot"])
        self.assertIn("sell_size", normalized["rows"][0])

    def test_alias_conflict(self):
        with self.assertRaises(ValueError):
            normalize_book({"symbol": "SBER@MISX", "is_data_snapshot": False,
                            "isDataSnapshot": True})

    def test_both_sides_rejected(self):
        value = row("buySize", "300", "20")
        value["sellSize"] = {"value": "20"}
        with self.assertRaises(ValueError):
            normalize_book({"symbol": "SBER@MISX", "rows": [value]})

    def test_invalid_action(self):
        with self.assertRaises(ValueError):
            normalize_book({"symbol": "SBER@MISX",
                            "rows": [row("buySize", "300", "20", 99)]})

    def test_missing_timestamp(self):
        value = row("buySize", "300", "20")
        del value["timestamp"]
        with self.assertRaises(ValueError):
            normalize_book({"symbol": "SBER@MISX", "rows": [value]})


if __name__ == "__main__":
    unittest.main()
