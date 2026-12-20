import unittest
from dataclasses import replace
from decimal import Decimal as D

from arbitrage.calendar_spread import CalendarPair, calendar_scenario
from arbitrage.pricing import Book, Fee, Instrument, LegCosts


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.pair = CalendarPair("STOCK",
            Instrument("NEAR", "RUB", 10, D("1"), D("1")),
            Instrument("FAR", "RUB", 20, D("1"), D("1")),
            100000, 200000)
        self.nb = Book("NEAR", D("990"), D("1000"), 50, 50, 1000)
        self.fb = Book("FAR", D("2100"), D("2120"), 10, 10, 1001)
        zero = LegCosts(Fee(D("0"), D("0")), Fee(D("0"), D("0")))
        self.kw = dict(direction="long_near_short_far", holding_ms=10000,
                       exit_near_value=D("120"), exit_far_spread=D("2"),
                       near_costs=zero, far_costs=zero, financing_per_bundle=D("5"),
                       reserve_per_bundle=D("3"), now_ms=1010, max_age_ms=100,
                       max_skew_ms=5, max_bundles=1)

    def scenario(self, **kw):
        return calendar_scenario(self.pair, self.nb, self.fb, **(self.kw | kw))

    def test_matched_lots_and_net(self):
        s = self.scenario()
        self.assertEqual((s.result.long_lots, s.result.short_lots), (2, 1))
        self.assertEqual(s.entry_spread_per_unit, D("5"))
        self.assertEqual(s.result.gross_cash, D("60"))
        self.assertEqual(s.result.net_cash, D("52"))

    def test_reverse_direction(self):
        s = self.scenario(direction="short_near_long_far", exit_far_spread=D("9"))
        self.assertEqual(s.entry_spread_per_unit, D("7"))
        self.assertEqual((s.result.long_lots, s.result.short_lots), (1, 2))
        self.assertEqual(s.result.gross_cash, D("40"))
        self.assertEqual(s.result.net_cash, D("32"))

    def test_adverse_widening(self):
        self.assertEqual(self.scenario(exit_far_spread=D("6")).result.net_cash, D("-28"))

    def test_nonzero_spread_preserved(self):
        self.assertEqual(self.scenario(exit_far_spread=D("5")).result.gross_cash, D("0"))

    def test_exit_must_precede_near_expiry(self):
        with self.assertRaisesRegex(ValueError, "expiry"):
            self.scenario(holding_ms=98990)

    def test_bad_expiry_order(self):
        with self.assertRaisesRegex(ValueError, "expiry"):
            replace(self.pair, far_expiry_ms=100000)

    def test_stale_data(self):
        with self.assertRaisesRegex(ValueError, "stale"):
            self.scenario(now_ms=1500)

    def test_insufficient_liquidity(self):
        self.nb = replace(self.nb, ask_lots=1)
        with self.assertRaisesRegex(ValueError, "liquidity"):
            self.scenario()

    def test_invalid_cost(self):
        with self.assertRaises(ValueError):
            self.scenario(financing_per_bundle=D("-1"))

    def test_invalid_direction(self):
        with self.assertRaisesRegex(ValueError, "direction"):
            self.scenario(direction="invalid")
