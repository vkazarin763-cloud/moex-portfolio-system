import unittest

from research.carver_moex.carver_ewmac import (
    EWMAC_RULES,
    calculate_ewmac_forecasts,
)


class CarverEwmacTests(unittest.TestCase):
    def test_book_example_rule_set_and_scalars(self):
        self.assertEqual(EWMAC_RULES, {
            (2, 8): 10.6, (4, 16): 7.5, (8, 32): 5.3,
            (16, 64): 3.75, (32, 128): 2.65, (64, 256): 1.87,
        })

    def test_uptrend_produces_positive_forecast(self):
        closes = [100.0 + i * 0.5 + i * i * 0.001 for i in range(100)]
        result = calculate_ewmac_forecasts(
            closes, rules={(4, 16): 7.5}
        )
        values = result["rules"]["ewmac_4_16"]["capped_forecast"]
        self.assertGreater(values[-1], 0.0)

    def test_downtrend_produces_negative_forecast(self):
        closes = [200.0 - i * 0.5 - i * i * 0.001 for i in range(100)]
        result = calculate_ewmac_forecasts(
            closes, rules={(4, 16): 7.5}
        )
        values = result["rules"]["ewmac_4_16"]["capped_forecast"]
        self.assertLess(values[-1], 0.0)

    def test_forecast_is_capped_at_plus_minus_20(self):
        closes = [100.0] * 30 + [100.0 + i * 5.0 for i in range(1, 50)]
        result = calculate_ewmac_forecasts(
            closes, rules={(2, 8): 10.6}
        )
        values = [x for x in result["rules"]["ewmac_2_8"]["capped_forecast"] if x is not None]
        self.assertTrue(values)
        self.assertLessEqual(max(values), 20.0)
        self.assertGreaterEqual(min(values), -20.0)

    def test_causality_prefix_does_not_change_past_forecasts(self):
        closes = [100.0 + i * 0.2 + (i % 7) * 0.1 for i in range(80)]
        prefix = calculate_ewmac_forecasts(
            closes[:60], rules={(8, 32): 5.3}
        )["rules"]["ewmac_8_32"]["capped_forecast"]
        full = calculate_ewmac_forecasts(
            closes, rules={(8, 32): 5.3}
        )["rules"]["ewmac_8_32"]["capped_forecast"][:60]
        self.assertEqual(prefix, full)

    def test_invalid_prices_and_spans_are_rejected(self):
        with self.assertRaises(ValueError):
            calculate_ewmac_forecasts([100.0, 0.0])
        with self.assertRaises(ValueError):
            calculate_ewmac_forecasts([100.0, 101.0], rules={(8, 4): 1.0})


if __name__ == "__main__":
    unittest.main()
