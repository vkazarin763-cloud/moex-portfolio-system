import unittest

from scripts.m4_iss_reference import (
    ReferenceDataError, load_lot_sizes, table_rows,
)


def payload(rows):
    return {
        "securities": {
            "columns": ["SECID", "LOTSIZE", "BOARDID"],
            "data": rows,
        }
    }


class M4IssReferenceTests(unittest.TestCase):
    def test_reads_real_lot_sizes_by_symbol(self):
        calls = []

        def fake_fetch(path, params):
            calls.append((path, params))
            return payload([
                ["AAA", 10, "TQBR"],
                ["BBB", "100", "TQBR"],
                ["OTHER", 1, "TQBR"],
            ])

        result = load_lot_sizes([
            {"symbol": "AAA", "engine": "stock", "market": "shares", "board": "TQBR"},
            {"symbol": "BBB", "engine": "stock", "market": "shares", "board": "TQBR"},
        ], fake_fetch)
        self.assertEqual(result["AAA"]["lot_size"], 10)
        self.assertEqual(result["BBB"]["lot_size"], 100)
        self.assertEqual(len(calls), 1)
        self.assertIn("LOTSIZE", calls[0][1]["securities.columns"])

    def test_missing_lot_size_is_rejected_not_defaulted(self):
        with self.assertRaises(ReferenceDataError):
            load_lot_sizes([
                {"symbol": "AAA", "engine": "stock", "market": "shares", "board": "TQBR"}
            ], lambda *_: payload([["AAA", None, "TQBR"]]))

    def test_missing_symbol_is_rejected(self):
        with self.assertRaises(ReferenceDataError):
            load_lot_sizes([
                {"symbol": "AAA", "engine": "stock", "market": "shares", "board": "TQBR"}
            ], lambda *_: payload([]))

    def test_duplicate_rows_are_rejected(self):
        with self.assertRaises(ReferenceDataError):
            load_lot_sizes([
                {"symbol": "AAA", "engine": "stock", "market": "shares", "board": "TQBR"}
            ], lambda *_: payload([["AAA", 10, "TQBR"], ["AAA", 10, "TQBR"]]))

    def test_incomplete_board_identity_is_rejected(self):
        with self.assertRaises(ReferenceDataError):
            load_lot_sizes([{"symbol": "AAA"}], lambda *_: payload([]))

    def test_instrument_groups_are_fetched_separately(self):
        paths = []

        def fake_fetch(path, params):
            paths.append(path)
            board = path.rsplit("/", 1)[-2]
            symbol = "AAA" if board == "TQBR" else "BBB"
            return payload([[symbol, 10, board]])

        result = load_lot_sizes([
            {"symbol": "AAA", "engine": "stock", "market": "shares", "board": "TQBR"},
            {"symbol": "BBB", "engine": "stock", "market": "shares", "board": "TQTF"},
        ], fake_fetch)
        self.assertEqual(set(result), {"AAA", "BBB"})
        self.assertEqual(len(paths), 2)


if __name__ == "__main__":
    unittest.main()
