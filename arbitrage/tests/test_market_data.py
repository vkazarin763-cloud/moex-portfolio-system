import unittest
from decimal import Decimal as D
from arbitrage.market_data import OrderBookState, timestamp_ms


def row(side, price, size, action="ACTION_ADD", stamp="2026-12-20T10:00:00Z", mpid=""):
    return {"price": {"value": price}, side: {"value": size},
            "action": action, "timestamp": stamp, "mpid": mpid}


def message(*rows, snapshot=False):
    return {"symbol": "TEST", "rows": list(rows), "is_data_snapshot": snapshot}


class BookTests(unittest.TestCase):
    def setUp(self):
        self.book = OrderBookState("TEST", D("10"))
        self.bid = row("buy_size", "100", "30")
        self.ask = row("sell_size", "101", "40")

    def snapshot(self):
        self.book.apply(message(self.bid, self.ask, snapshot=True))

    def test_snapshot_and_units(self):
        self.snapshot()
        b = self.book.best()
        self.assertEqual((b.bid, b.ask, b.bid_lots, b.ask_lots),
                         (D("100"), D("101"), 3, 4))

    def test_partial_update_preserves_other_side(self):
        self.snapshot()
        self.book.apply(message(row("buy_size", "100", "20", "ACTION_UPDATE",
                                    "2026-12-20T10:00:01Z")))
        b = self.book.best()
        self.assertEqual((b.bid_lots, b.ask_lots), (2, 4))
        self.assertEqual(b.timestamp_ms, timestamp_ms(self.ask["timestamp"]))

    def test_remove_best_reveals_next(self):
        self.book.apply(message(self.bid, self.ask,
                                row("buy_size", "99", "50"), snapshot=True))
        self.book.apply(message(row("buy_size", "100", "0", "ACTION_REMOVE")))
        self.assertEqual(self.book.best().bid, D("99"))

    def test_missing_snapshot(self):
        with self.assertRaisesRegex(ValueError, "before snapshot"):
            self.book.apply(message(self.bid))
        self.assertIsNone(self.book.best())

    def test_unknown_update_invalidates(self):
        self.snapshot()
        with self.assertRaises(ValueError):
            self.book.apply(message(row("buy_size", "98", "10", "ACTION_UPDATE")))
        self.assertIsNone(self.book.best())

    def test_out_of_order_invalidates(self):
        self.snapshot()
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            self.book.apply(message(row("buy_size", "100", "10", "ACTION_UPDATE",
                                        "2026-12-20T09:59:59Z")))
        self.assertIsNone(self.book.best())

    def test_reconnect_requires_snapshot(self):
        self.snapshot()
        self.book.clear()
        self.assertIsNone(self.book.best())
        with self.assertRaises(ValueError):
            self.book.apply(message(self.bid))

    def test_crossed_and_one_sided_book_not_usable(self):
        self.book.apply(message(self.bid, row("sell_size", "99", "40"), snapshot=True))
        self.assertIsNone(self.book.best())
        self.book.apply(message(self.bid, snapshot=True))
        self.assertIsNone(self.book.best())

    def test_snapshot_replaces_old_levels(self):
        self.snapshot()
        self.book.apply(message(row("buy_size", "98", "10"), self.ask, snapshot=True))
        self.assertEqual(self.book.best().bid, D("98"))

    def test_aggregate_distinct_participants(self):
        self.book.apply(message(self.bid, self.ask,
                                row("buy_size", "100", "15", mpid="X"), snapshot=True))
        self.assertEqual(self.book.best().bid_lots, 4)

    def test_snapshot_accepts_update_as_full_level(self):
        self.book.apply(message(row("buy_size", "100", "30", "ACTION_UPDATE"),
                                row("sell_size", "101", "40", "ACTION_UPDATE"),
                                snapshot=True))
        self.assertEqual(self.book.best().bid_lots, 3)
        self.book.apply(message(row("buy_size", "98", "20", "ACTION_UPDATE"),
                                self.ask, snapshot=True))
        self.assertEqual(self.book.best().bid, D("98"))

    def test_snapshot_remove_rejected(self):
        self.snapshot()
        with self.assertRaisesRegex(ValueError, "unexpected snapshot action"):
            self.book.apply(message(row("buy_size", "100", "0", "ACTION_REMOVE"),
                                    self.ask, snapshot=True))
        self.assertIsNone(self.book.best())

    def test_snapshot_duplicate_rejected(self):
        with self.assertRaisesRegex(ValueError, "ambiguous snapshot level"):
            self.book.apply(message(self.bid, self.bid, self.ask, snapshot=True))
        self.assertIsNone(self.book.best())

    def test_independent_level_timestamps(self):
        self.book.apply(message(self.bid,
                                row("sell_size", "101", "40", stamp="2026-12-20T10:00:05Z"),
                                snapshot=True))
        self.book.apply(message(row("buy_size", "100", "20", "ACTION_UPDATE",
                                    "2026-12-20T10:00:01Z")))
        self.assertEqual(self.book.best().bid_lots, 2)
        self.book.apply(message(row("buy_size", "100", "0", "ACTION_REMOVE",
                                    "2026-12-20T10:00:02Z")))
        self.assertIsNone(self.book.best())
        self.book.apply(message(row("buy_size", "99", "50", "ACTION_ADD",
                                    "2026-12-20T10:00:03Z")))
        self.assertEqual(self.book.best().bid, D("99"))

    def test_older_same_level_still_invalidates(self):
        self.snapshot()
        self.book.apply(message(row("buy_size", "100", "20", "ACTION_UPDATE",
                                    "2026-12-20T10:00:02Z")))
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            self.book.apply(message(row("buy_size", "100", "30", "ACTION_UPDATE",
                                        "2026-12-20T10:00:01Z")))
        self.assertIsNone(self.book.best())
