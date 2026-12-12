import unittest

from signal_hub.independent_virtual_ledger import (
    _commission, _contract_multiplier, _instrument_kind, _gross_pnl,
)


class IndependentVirtualLedgerTests(unittest.TestCase):
    def test_stock_commission_matches_finam_buy_sell_tariff(self):
        self.assertEqual(_commission(100.0, "stock", 1.0, True, "LONG"), 0.0)
        self.assertAlmostEqual(_commission(100.0, "stock", 1.0, False, "LONG"), 0.28)
        self.assertAlmostEqual(_commission(100.0, "stock", 1.0, True, "SHORT"), 0.28)
        self.assertEqual(_commission(100.0, "stock", 1.0, False, "SHORT"), 0.0)

    def test_futures_commission_matches_finam_turnover_tariff(self):
        self.assertEqual(_commission(1000.0, "future", 10.0, True, "LONG"), 0.0)
        self.assertAlmostEqual(_commission(1000.0, "future", 10.0, False, "LONG"), 8.0)
        self.assertAlmostEqual(_commission(1000.0, "future", 10.0, True, "SHORT"), 8.0)
        self.assertEqual(_commission(1000.0, "future", 10.0, False, "SHORT"), 0.0)

    def test_future_multiplier_requires_explicit_Finam_metadata(self):
        self.assertEqual(_contract_multiplier({"future_details": {"contract_size": 10}}), 10.0)
        self.assertEqual(_contract_multiplier({"contract_multiplier": {"value": "5"}}), 5.0)
        self.assertIsNone(_contract_multiplier({"future_details": {"lot_size": 10}}))
        self.assertIsNone(_contract_multiplier({"future_details": {}}))

    def test_instrument_type_uses_finam_mic(self):
        self.assertEqual(_instrument_kind("SBER@MISX"), "stock")
        self.assertEqual(_instrument_kind("SiZ6@RTSX"), "future")
        self.assertEqual(_instrument_kind("BR-1.27@RUSX"), "future")

    def test_gross_pnl_respects_long_short_and_contract_multiplier(self):
        self.assertEqual(_gross_pnl(100, 110, "LONG", "stock", 1), 10)
        self.assertEqual(_gross_pnl(100, 90, "SHORT", "stock", 1), 10)
        self.assertEqual(_gross_pnl(100, 110, "LONG", "future", 10), 100)


if __name__ == "__main__":
    unittest.main()
