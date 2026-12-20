import unittest
from decimal import Decimal as D
from arbitrage.market_data import OrderBookState
from arbitrage.rest_verify import fingerprint, rest_fingerprint, compare


class RestVerifyTests(unittest.TestCase):
    def setUp(self):
        self.symbol = "TEST@RTSX"
        stamp = "2026-12-20T13:00:00Z"
        self.rows = [
            {"price": "100", "buy_size": "2.5", "timestamp": stamp},
            {"price": "100", "buy_size": "1.25", "timestamp": stamp, "mpid": "B"},
            {"price": "101", "sell_size": "3.75", "timestamp": stamp},
            {"price": "99", "buy_size": "20", "timestamp": stamp},
        ]
        self.payload = {"symbol": self.symbol, "orderbook": {"rows": self.rows}}
        self.fp = (D("100"), D("101"), D("3.75"), D("3.75"))

    def test_exact_raw_depth(self):
        self.assertEqual(rest_fingerprint(self.symbol, self.payload), self.fp)

    def test_invalid_identity(self):
        with self.assertRaises(ValueError):
            rest_fingerprint("OTHER@RTSX", self.payload)

    def test_not_ready(self):
        self.assertIsNone(fingerprint(OrderBookState(self.symbol, D("1"))))

    def test_nested_identity(self):
        self.payload["orderbook"]["symbol"] = "OTHER@RTSX"
        with self.assertRaises(ValueError):
            rest_fingerprint(self.symbol, self.payload)

    def check(self, rest=None, **kw):
        return compare(self.fp, self.fp, self.fp if rest is None else rest,
                       **(dict(revision_before=3, revision_after=3,
                               elapsed_ms=120, max_rtt_ms=1000) | kw))

    def test_match(self):
        self.assertEqual(self.check(), "price_and_raw_size_match")

    def test_size_mismatch(self):
        self.assertEqual(self.check(rest=(D("100"), D("101"), D("4"), D("3.75"))),
                         "price_only_match")

    def test_price_mismatch(self):
        self.assertEqual(self.check(rest=(D("99"), D("101"), D("4"), D("3.75"))),
                         "price_mismatch")

    def test_revision_changed_even_if_prices_identical(self):
        self.assertEqual(self.check(revision_after=4), "ws_changed_during_request")

    def test_slow(self):
        self.assertEqual(self.check(elapsed_ms=1001), "slow_rest")

    def test_missing(self):
        self.assertEqual(compare(None,self.fp,self.fp,revision_before=3,
            revision_after=3,elapsed_ms=120,max_rtt_ms=1000), "missing_book")
