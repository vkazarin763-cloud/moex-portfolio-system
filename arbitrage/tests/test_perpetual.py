import unittest
from dataclasses import replace
from decimal import Decimal as D

from arbitrage.cash_carry import CarryCosts
from arbitrage.perpetual import perpetual_scenario
from arbitrage.pricing import Book, Fee, Instrument, LegCosts


class PerpetualTests(unittest.TestCase):
    def setUp(self):
        self.stock = Instrument("STOCK", "RUB", 10, D("10"), D("10"))
        self.future = Instrument("PERP", "RUB", 100, D("100"), D("100"))
        self.sb = Book("STOCK", D("99"), D("100"), 50, 50, 1000)
        self.fb = Book("PERP", D("101"), D("102"), 5, 5, 1001)
        zero = LegCosts(Fee(D("0"), D("0")), Fee(D("0"), D("0")))
        self.kw = dict(direction="long_stock_short_future", holding_ms=3600000,
                       exit_stock_value=D("98"), exit_future_basis=D(".2"),
                       funding_receipt_per_bundle=D("10"), stock_costs=zero,
                       future_costs=zero, carry=CarryCosts(D("12"), D("0"), D("0"), D("3")),
                       now_ms=1010, max_age_ms=100, max_skew_ms=5, max_bundles=1)

    def scenario(self, **kw):
        return perpetual_scenario(self.stock, self.future, self.sb, self.fb, **(self.kw | kw))

    def test_matched_lots_and_basis(self):
        s = self.scenario()
        self.assertEqual((s.result.long_lots, s.result.short_lots), (10, 1))
        self.assertEqual(s.entry_basis_per_share, D("1"))
        self.assertEqual(s.result.gross_cash, D("80"))
        self.assertEqual(s.result.net_cash, D("75"))

    def test_funding_payment(self):
        self.assertEqual(self.scenario(funding_receipt_per_bundle=D("-10")).result.net_cash, D("55"))

    def test_widening_basis_loses(self):
        self.assertLess(self.scenario(exit_future_basis=D("2")).result.net_cash, 0)

    def test_reverse_direction(self):
        self.fb = replace(self.fb, bid=D("97"), ask=D("98"))
        s = self.scenario(direction="short_stock_long_future", exit_future_basis=D("0"))
        self.assertEqual(s.entry_basis_per_share, D("-1"))
        self.assertEqual(s.result.gross_cash, D("100"))
        self.assertEqual((s.result.long_lots, s.result.short_lots), (1, 10))

    def test_explicit_horizon_required(self):
        with self.assertRaises(ValueError):
            self.scenario(holding_ms=0)

    def test_invalid_funding(self):
        with self.assertRaises(ValueError):
            self.scenario(funding_receipt_per_bundle=D("NaN"))

    def test_stale_data(self):
        with self.assertRaisesRegex(ValueError, "stale"):
            self.scenario(now_ms=1500)

    def test_insufficient_displayed_liquidity(self):
        self.sb = replace(self.sb, ask_lots=9)
        with self.assertRaisesRegex(ValueError, "liquidity"):
            self.scenario()

    def test_invalid_direction(self):
        with self.assertRaises(ValueError):
            self.scenario(direction="invalid")
