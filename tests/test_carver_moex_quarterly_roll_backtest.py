import unittest
from datetime import date

from research.carver_moex.strategy_backtest_quarterly import (
    _execution_cost,
    _simulate,
)


class QuarterlyRollBacktestTests(unittest.TestCase):
    def setUp(self):
        d1, d2, d3 = date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)
        self.dates = [d1, d2, d3]
        self.indexes = {
            "SiH5": {
                d1: {"close": 100.0},
                d2: {"close": 101.0},
            },
            "SiM5": {
                d2: {"close": 110.0},
                d3: {"close": 112.0},
            },
        }
        self.roll = {
            "outgoing_secid": "SiH5",
            "incoming_secid": "SiM5",
            "proposed_roll_date": d2.isoformat(),
        }
        self.rows = [
            {"date": d1.isoformat(), "contract_during_day": "SiH5",
             "active_after_close": "SiH5", "raw_close": 100.0,
             "is_roll_date": False, "roll": None},
            {"date": d2.isoformat(), "contract_during_day": "SiH5",
             "active_after_close": "SiM5", "raw_close": 101.0,
             "is_roll_date": True, "roll": self.roll},
            {"date": d3.isoformat(), "contract_during_day": "SiM5",
             "active_after_close": "SiM5", "raw_close": 112.0,
             "is_roll_date": False, "roll": None},
        ]

    def test_roll_gap_is_not_booked_as_trading_pnl(self):
        series = {"rows": self.rows, "dates": self.dates, "indexes": self.indexes}
        result = _simulate(series, [1, 1, 1], 0.0, 0, 0.0)
        # Old contract: 100 -> 101. New contract: 110 -> 112.
        # The 9-point inter-expiry gap is not P/L.
        self.assertEqual(result["gross_pnl_rub_per_contract"], 3.0)

    def test_long_roll_closes_old_contract_and_opens_new_contract(self):
        commission, tick_cost, orders = _execution_cost(
            1, 1, self.rows[1], self.indexes, self.dates[1], 1.0, 0.0008
        )
        self.assertAlmostEqual(commission, 101.0 * 0.0008)
        self.assertEqual(tick_cost, 2.0)
        self.assertEqual(orders, 2)

    def test_short_roll_charges_sell_fee_on_incoming_contract(self):
        commission, tick_cost, orders = _execution_cost(
            -1, -1, self.rows[1], self.indexes, self.dates[1], 1.0, 0.0008
        )
        self.assertAlmostEqual(commission, 110.0 * 0.0008)
        self.assertEqual(tick_cost, 2.0)
        self.assertEqual(orders, 2)

    def test_reversal_charges_two_sell_sides_only_when_applicable(self):
        row = dict(self.rows[0])
        commission, tick_cost, orders = _execution_cost(
            1, -1, row, self.indexes, self.dates[0], 1.0, 0.0008
        )
        self.assertAlmostEqual(commission, 2 * 100.0 * 0.0008)
        self.assertEqual(tick_cost, 2.0)
        self.assertEqual(orders, 2)


if __name__ == "__main__":
    unittest.main()
