import unittest
from decimal import Decimal as D
from arbitrage.pricing import Fee
from arbitrage.fees import SideCharges, Tariff
from arbitrage.trade_spec_probe import parse_params


class FeeAndSpecTests(unittest.TestCase):
    def setUp(self):
        zero = Fee(D("0"), D("0"))
        self.buy = SideCharges(zero, Fee(D(".0001"), D("1")), zero)
        self.sell = SideCharges(Fee(D(".0028"), D("0")), Fee(D(".0001"), D("1")), zero)
        self.tariff = Tariff(self.buy, self.sell)
        self.params = {"symbol": "TEST@MISX", "trade_lot_size": "10",
                       "is_tradable": True, "longable": {"value": "AVAILABLE"},
                       "shortable": {"value": "NOT_AVAILABLE"}}

    def test_long_fee_direction(self):
        costs = self.tariff.round_trip("long")
        self.assertEqual(costs.entry, Fee(D(".0001"), D("1")))
        self.assertEqual(costs.exit, Fee(D(".0029"), D("1")))

    def test_short_fee_direction(self):
        costs = self.tariff.round_trip("short")
        self.assertEqual(costs.entry.rate, D(".0029"))
        self.assertEqual(costs.exit.rate, D(".0001"))

    def test_unknown_direction(self):
        with self.assertRaises(ValueError):
            self.tariff.round_trip("other")

    def test_missing_component(self):
        with self.assertRaises(ValueError):
            SideCharges(None, self.buy.exchange, self.buy.clearing)

    def test_trade_lot(self):
        self.assertEqual(parse_params("TEST@MISX", self.params), 10)

    def test_unknown_lot(self):
        self.params["trade_lot_size"] = "0"
        with self.assertRaises(ValueError):
            parse_params("TEST@MISX", self.params)

    def test_missing_permissions(self):
        del self.params["shortable"]
        with self.assertRaises(ValueError):
            parse_params("TEST@MISX", self.params)

    def test_identity(self):
        with self.assertRaises(ValueError):
            parse_params("OTHER@MISX", self.params)
