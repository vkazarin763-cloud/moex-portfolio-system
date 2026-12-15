import unittest

from research.carver_moex.carver_portfolio import (
    annual_cash_vol_target,
    daily_cash_vol_target,
    instrument_value_vol_from_point_vol,
    average_position_at_subsystem_level,
    subsystem_position,
    weighted_combined_forecast,
    diversification_multiplier,
    portfolio_position,
)


class CarverPortfolioTests(unittest.TestCase):
    def test_cash_vol_target_uses_256_business_days(self):
        self.assertEqual(annual_cash_vol_target(1_000_000, 16), 160_000)
        self.assertEqual(daily_cash_vol_target(1_000_000, 16), 625)

    def test_contract_value_vol_and_average_position(self):
        value_vol = instrument_value_vol_from_point_vol(25, 10)
        self.assertEqual(value_vol, 250)
        self.assertEqual(average_position_at_subsystem_level(625, value_vol), 2.5)

    def test_subsystem_position_scales_forecast_against_ten(self):
        self.assertEqual(subsystem_position(2.5, 10), 2.5)
        self.assertEqual(subsystem_position(2.5, -5), -1.25)

    def test_weighted_forecast_applies_fdm_then_cap(self):
        result = weighted_combined_forecast(
            {"fast": 10, "slow": 20},
            {"fast": 0.25, "slow": 0.75},
            diversification_multiplier=2,
        )
        self.assertEqual(result, 20)

    def test_weights_and_idm(self):
        idm = diversification_multiplier(
            [0.5, 0.5],
            [[1.0, 0.0], [0.0, 1.0]],
        )
        self.assertAlmostEqual(idm, 2 ** 0.5)
        self.assertAlmostEqual(portfolio_position(4, 0.25, idm), 4 * 0.25 * idm)

    def test_rejects_implicit_or_invalid_weights(self):
        with self.assertRaises(ValueError):
            weighted_combined_forecast({"a": 1, "b": 2}, {"a": 0.5, "b": 0.4})
        with self.assertRaises(ValueError):
            diversification_multiplier([0.5, 0.4], [[1, 0], [0, 1]])

    def test_rejects_forecast_outside_cap(self):
        with self.assertRaises(ValueError):
            subsystem_position(1, 21)


if __name__ == "__main__":
    unittest.main()
