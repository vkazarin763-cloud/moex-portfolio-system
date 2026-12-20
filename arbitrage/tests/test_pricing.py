"""Offline unit tests. No credentials, market calls or order submission."""
import unittest
from dataclasses import replace
from decimal import Decimal as D

from arbitrage.pricing import Book, Fee, Instrument, LegCosts, evaluate


class PricingTests(unittest.TestCase):
    def setUp(self):
        self.long = Instrument("STOCK", "RUB", 10, D("10"), D("10"))
        self.short = Instrument("FUTURE", "RUB", 20, D("20"), D("20"))
        self.lb = Book("STOCK", D("100"), D("101"), 10, 10, 1000)
        self.sb = Book("FUTURE", D("106"), D("107"), 5, 5, 1001)
        self.kw = dict(
            exit_long_bid=D("103"), exit_short_ask=D("103"),
            long_costs=LegCosts(Fee(D(".001"), D("0")), Fee(D(".001"), D("0"))),
            short_costs=LegCosts(Fee(D(".001"), D("1")), Fee(D(".001"), D("1"))),
            other_cost_per_bundle=D("3"), carry_cost_per_bundle=D("4"),
            now_ms=1010, max_age_ms=100, max_skew_ms=5, max_bundles=1,
        )

    def run_eval(self, lb=None, sb=None, **kw):
        return evaluate(self.long, self.short, lb or self.lb, sb or self.sb,
                        **(self.kw | kw))

    def test_matched_lots_and_all_costs(self):
        r = self.run_eval()
        self.assertEqual((r.long_lots, r.short_lots, r.hedge_units), (2, 1, 20))
        self.assertEqual(r.entry_long_ask, D("101"))
        self.assertEqual(r.entry_short_bid, D("106"))
        self.assertEqual(r.gross_cash, D("100"))
        self.assertEqual(r.fee_cash, D("10.26"))
        self.assertEqual(r.net_cash, D("82.74"))
        self.assertEqual(r.entry_turnover_cash, D("4140"))

    def test_negative_net_is_not_hidden(self):
        r = self.run_eval(exit_long_bid=D("101"), exit_short_ask=D("106"))
        self.assertEqual(r.gross_cash, D("0"))
        self.assertLess(r.net_cash, 0)

    def test_stale_book(self):
        with self.assertRaisesRegex(ValueError, "stale"):
            self.run_eval(now_ms=1200)

    def test_future_timestamp(self):
        with self.assertRaisesRegex(ValueError, "future-dated"):
            self.run_eval(now_ms=999)

    def test_skew(self):
        with self.assertRaisesRegex(ValueError, "skew"):
            self.run_eval(sb=replace(self.sb, timestamp_ms=990))

    def test_insufficient_book(self):
        with self.assertRaisesRegex(ValueError, "liquidity"):
            self.run_eval(lb=replace(self.lb, ask_lots=1))

    def test_book_caps_size(self):
        r = self.run_eval(lb=replace(self.lb, ask_lots=5), max_bundles=100)
        self.assertEqual((r.long_lots, r.short_lots), (4, 2))

    def test_wrong_symbol(self):
        with self.assertRaisesRegex(ValueError, "mismatch"):
            self.run_eval(sb=replace(self.sb, symbol="OTHER"))

    def test_carry_receipt(self):
        r = self.run_eval(carry_cost_per_bundle=D("-4"))
        self.assertEqual(r.net_cash, D("90.74"))

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            self.run_eval(exit_long_bid=D("NaN"))
        with self.assertRaises(ValueError):
            self.run_eval(other_cost_per_bundle=D("-1"))
        with self.assertRaises(ValueError):
            replace(self.lb, bid=D("102"))


if __name__ == "__main__":
    unittest.main()
