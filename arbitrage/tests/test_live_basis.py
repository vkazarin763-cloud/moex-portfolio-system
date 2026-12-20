import unittest
from decimal import Decimal as D
from dataclasses import replace
from arbitrage.live_basis import PAIRS, observe_basis
from arbitrage.pricing import Book


class BasisTests(unittest.TestCase):
    def setUp(self):
        self.pair = next(p for p in PAIRS if p.name == "LKOH/LKH7")
        self.books = {self.pair.left: Book(self.pair.left,D("5400"),D("5402"),1,1,1000),
                      self.pair.right: Book(self.pair.right,D("55930"),D("55966"),1,1,1001)}

    def observe(self, **kw):
        return observe_basis(self.pair,self.books,**(dict(now_ms=1010,
            max_age_ms=100,max_skew_ms=20)|kw))

    def test_native_quote_scale(self):
        r=self.observe()
        self.assertEqual(r["status"],"observed")
        self.assertEqual(D(r["narrowing_basis_rub_per_share"]),D("191"))
        self.assertEqual(D(r["widening_basis_rub_per_share"]),D("196.6"))
        self.assertEqual(D(r["mid_basis_rub_per_share"]),D("193.8"))

    def test_stale(self):
        self.assertEqual(self.observe(now_ms=1200)["status"],"stale")

    def test_missing(self):
        del self.books[self.pair.right]
        self.assertEqual(self.observe()["status"],"missing_book")

    def test_skew(self):
        self.books[self.pair.right]=replace(self.books[self.pair.right],timestamp_ms=970)
        self.assertEqual(self.observe()["status"],"skew")

    def test_future_timestamp(self):
        self.assertEqual(self.observe(now_ms=999)["status"],"future_timestamp")

    def test_locked(self):
        self.books[self.pair.left]=replace(self.books[self.pair.left],ask=D("5400"))
        self.assertEqual(self.observe()["status"],"locked_or_crossed")
