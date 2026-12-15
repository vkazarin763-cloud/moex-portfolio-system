import unittest
from datetime import date, timedelta

from research.carver_moex.carver_instrument_correlation import (
    build_instrument_correlation_history,
)


class CarverInstrumentCorrelationTests(unittest.TestCase):
    def _series(self, values):
        start = date(2024, 1, 5)
        return {
            (start + timedelta(days=7 * i)).isoformat(): float(value)
            for i, value in enumerate(values)
        }

    def test_weekly_ewma_correlation_and_floor(self):
        pattern = [float((i % 7) - 3) for i in range(35)]
        inverse = [-x for x in pattern]
        result = build_instrument_correlation_history(
            {"A": self._series(pattern), "B": self._series(pattern),
             "C": self._series(inverse)}
        )
        latest = result["weekly_history"][-1]
        self.assertEqual(latest["correlations"]["A"]["B"], 1.0)
        self.assertEqual(latest["correlations"]["A"]["C"], 0.0)
        self.assertEqual(latest["observation_counts"]["A"]["B"], 34)
        self.assertEqual(result["ewma_span_weekly_observations"], 25)
        self.assertFalse(result["positions_or_idm_generated"])

    def test_minimum_observations_and_causal_prefix(self):
        values = [float((i % 5) + i * 0.1) for i in range(30)]
        a, b = self._series(values), self._series([x * 2 for x in values])
        short = build_instrument_correlation_history(
            {"A": dict(list(a.items())[:19]), "B": dict(list(b.items())[:19])}
        )
        self.assertEqual(short["weekly_history"][-1]["correlations"]["A"]["B"], 0.99)
        self.assertEqual(short["weekly_history"][-1]["observation_counts"]["A"]["B"], 18)
        full = build_instrument_correlation_history({"A": a, "B": b})
        prefix = build_instrument_correlation_history(
            {"A": dict(list(a.items())[:25]), "B": dict(list(b.items())[:25])}
        )
        self.assertEqual(
            prefix["weekly_history"][-1]["correlations"],
            full["weekly_history"][24]["correlations"],
        )

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(ValueError):
            build_instrument_correlation_history({"A": {}, "B": {}})
        with self.assertRaises(ValueError):
            build_instrument_correlation_history(
                {"A": {"2024-01-01": float("nan")},
                 "B": {"2024-01-01": 1.0}}
            )

    def test_expanding_correlation_refits_are_annual_not_weekly(self):
        values = [float((i % 9) - 4 + i * 0.01) for i in range(165)]
        a, b = self._series(values), self._series([x * 1.5 for x in values])
        result = build_instrument_correlation_history({"A": a, "B": b})
        self.assertGreaterEqual(len(result["history"]), 2)
        self.assertTrue(result["history"][0]["no_data_fallback"])
        self.assertFalse(result["history"][-1]["no_data_fallback"])
        self.assertEqual(result["refit_frequency"], "365D (pysystemtrade correlation_over_time default interval_frequency=12M)")


if __name__ == "__main__":
    unittest.main()
