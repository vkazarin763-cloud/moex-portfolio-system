import unittest

from signal_hub.trade_costs import estimate_round_trip_costs


class TradeCostTests(unittest.TestCase):
    def test_stock_sell_side_commission_and_spread_are_included(self):
        result = estimate_round_trip_costs(
            "MAGN@MISX", "SHORT", 18.87, 18.93,
            [18.745, 18.625, 18.60], 18.86, 18.88,
        )
        self.assertTrue(result["available"])
        self.assertEqual(result["instrument_type"], "stock")
        self.assertEqual(result["commission_rate_sell_side"], 0.0028)
        self.assertAlmostEqual(result["spread_cost_per_unit"], 0.02)
        self.assertAlmostEqual(result["commission_to_stop_per_unit"], 18.87 * 0.0028)
        self.assertGreater(result["net_risk_per_unit"], 0.06)

    def test_tp1_that_does_not_cover_costs_is_not_viable(self):
        result = estimate_round_trip_costs(
            "MAGN@MISX", "SHORT", 18.87, 18.93,
            [18.85, 18.80, 18.70], 18.86, 18.88,
        )
        self.assertFalse(result["tp1_net_positive"])

    def test_futures_use_finam_sell_side_rate(self):
        result = estimate_round_trip_costs(
            "SiZ6@RTSX", "LONG", 90000, 89900,
            [90200, 90400, 90600], 89990, 90010,
        )
        self.assertTrue(result["available"])
        self.assertEqual(result["instrument_type"], "future")
        self.assertEqual(result["commission_rate_sell_side"], 0.0008)

    def test_unknown_instrument_type_fails_closed(self):
        result = estimate_round_trip_costs(
            "UNKNOWN@OTHER", "LONG", 100, 99, [102, 103, 104], 99.9, 100.1,
        )
        self.assertFalse(result["available"])


if __name__ == "__main__":
    unittest.main()
