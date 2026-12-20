"""Synthetic cash-and-carry scenarios; no real market or account data."""
import unittest
from dataclasses import replace
from decimal import Decimal as D

from arbitrage.cash_carry import DatedPair, CarryCosts, dated_scenario
from arbitrage.pricing import Book, Fee, Instrument, LegCosts


class CashCarryTests(unittest.TestCase):
    def setUp(self):
        # Stock quoted per share, futures per ten-share contract.
        self.pair = DatedPair(Instrument("STOCK", "RUB", 1, D("1"), D("1")),
                              Instrument("FUT", "RUB", 10, D("1"), D("1")), 100000)
        self.stock = Book("STOCK", D("99"), D("100"), 50, 50, 1000)
        self.future = Book("FUT", D("1050"), D("1060"), 5, 5, 1001)
        self.zero = LegCosts(Fee(D("0"), D("0")), Fee(D("0"), D("0")))
        self.kw = dict(direction="cash_and_carry", settlement_stock=D("120"),
                       settlement_future_basis=D("0"), stock_costs=self.zero,
                       future_costs=self.zero, carry=CarryCosts(D("12"), D("0"), D("3"), D("2")),
                       now_ms=1010, max_age_ms=100, max_skew_ms=5, max_bundles=1)

    def scenario(self, **kw):
        return dated_scenario(self.pair, self.stock, self.future, **(self.kw | kw))

    def test_contract_quoted_in_total_value(self):
        s = self.scenario()
        self.assertEqual(s.entry_basis_per_share, D("5"))
        self.assertEqual((s.result.long_lots, s.result.short_lots), (10, 1))
        self.assertEqual(s.result.gross_cash, D("50"))
        self.assertEqual(s.result.net_cash, D("39"))

    def test_convergence_gross_independent_of_terminal_stock_price(self):
        self.assertEqual(self.scenario(settlement_stock=D("60")).result.gross_cash, D("50"))

    def test_residual_basis_reduces_cash_and_carry(self):
        self.assertEqual(self.scenario(settlement_future_basis=D("2")).result.gross_cash, D("30"))

    def test_reverse_direction(self):
        s = self.scenario(direction="reverse_cash_and_carry",
                          carry=CarryCosts(D("0"), D("5"), D("-2"), D("1")))
        self.assertEqual(s.entry_basis_per_share, D("7"))
        self.assertEqual((s.result.long_lots, s.result.short_lots), (1, 10))
        self.assertEqual(s.result.gross_cash, D("-70"))
        self.assertEqual(s.result.net_cash, D("-78"))

    def test_per_share_future_quote(self):
        self.pair = replace(self.pair, future=Instrument("FUT", "RUB", 10, D("10"), D("10")))
        self.future = replace(self.future, bid=D("105"), ask=D("106"))
        self.assertEqual(self.scenario().result.net_cash, D("39"))

    def test_fees_reduce_result(self):
        fees = LegCosts(Fee(D(".001"), D("0")), Fee(D(".001"), D("0")))
        s = self.scenario(stock_costs=fees, future_costs=fees)
        self.assertEqual(s.result.fee_cash, D("4.45"))
        self.assertEqual(s.result.net_cash, D("34.55"))

    def test_expired_contract(self):
        with self.assertRaisesRegex(ValueError, "expired"):
            self.scenario(now_ms=100000)

    def test_stale_book(self):
        with self.assertRaisesRegex(ValueError, "stale"):
            self.scenario(now_ms=1200)

    def test_invalid_direction(self):
        with self.assertRaisesRegex(ValueError, "direction"):
            self.scenario(direction="unknown")


if __name__ == "__main__":
    unittest.main()
