import unittest
from datetime import date, timedelta

from research.carver_moex.carver_forecast_combination import (
    combine_forecasts,
    expanding_fdm,
    forecast_correlation_matrix,
    forecast_diversification_multiplier,
    build_pooled_weekly_fdm,
    _weekly_alpha_from_daily_span,
)


class CarverForecastCombinationTests(unittest.TestCase):
    def test_daily_fdm_smoothing_span_is_converted_to_weekly_decay(self):
        daily_alpha = 2.0 / 126.0
        expected_weekly_alpha = 1.0 - (1.0 - daily_alpha) ** 5
        actual = _weekly_alpha_from_daily_span(125)
        self.assertAlmostEqual(actual, expected_weekly_alpha)
        self.assertAlmostEqual(2.0 / actual - 1.0, 25.04, places=1)

    def test_perfectly_correlated_rules_have_fdm_one(self):
        rows = [{"a": float(i), "b": float(i)} for i in range(30)]
        corr = forecast_correlation_matrix(rows, ["a", "b"])
        self.assertAlmostEqual(forecast_diversification_multiplier(corr, [0.5, 0.5]), 1.0)

    def test_uncorrelated_rules_have_diversification(self):
        rows = [{"a": float(i), "b": float((i * 7) % 13)} for i in range(100)]
        corr = forecast_correlation_matrix(rows, ["a", "b"])
        fdm = forecast_diversification_multiplier(corr, [0.5, 0.5])
        self.assertGreaterEqual(fdm, 1.0)
        self.assertLessEqual(fdm, 2.5)

    def test_negative_correlations_are_floored_before_fdm(self):
        rows = [{"a": float(i), "b": float(-i)} for i in range(30)]
        corr = forecast_correlation_matrix(rows, ["a", "b"], floor_at_zero=True)
        self.assertEqual(corr[0][1], 0.0)
        self.assertAlmostEqual(forecast_diversification_multiplier(corr, [0.5, 0.5]), 2 ** 0.5)

    def test_equal_weight_six_rule_combination_and_cap(self):
        names = ["a", "b", "c", "d", "e", "f"]
        forecasts = {name: 18.0 for name in names}
        weights = {name: 1.0 / 6 for name in names}
        self.assertEqual(combine_forecasts(forecasts, weights, 1.26), 20.0)

    def test_expanding_fdm_uses_only_prior_observations(self):
        rows = [{"a": float(i), "b": float((i * 7) % 17)} for i in range(40)]
        weights = {"a": 0.5, "b": 0.5}
        result = expanding_fdm(rows, ["a", "b"], weights, min_periods=10, smoothing_span=5)
        prefix = expanding_fdm(rows[:25], ["a", "b"], weights, min_periods=10, smoothing_span=5)
        self.assertEqual(result[:25], prefix)
        self.assertTrue(result[0]["warmup"])
        self.assertFalse(result[11]["warmup"])

    def test_pooled_weekly_fdm_is_shared_and_causal(self):
        names = ["a", "b"]
        reports = []
        for secid, offset in [("IMOEXF", 0.0), ("CNYRUBF", 1.0), ("USDRUBF", 2.0)]:
            history = []
            for i in range(35):
                history.append({
                    "date": (date(2025, 1, 1) + timedelta(days=i)).isoformat(),
                    "rule_forecasts": {"a": float((i % 19) - 9 + offset), "b": float(((i * 7) % 17) - 8 + offset)},
                })
            reports.append({"secid": secid, "history": history})
        weights = {"a": 0.5, "b": 0.5}
        result = build_pooled_weekly_fdm(reports, names, weights, min_periods=10, smoothing_span=5)
        self.assertEqual(set(result), {"IMOEXF", "CNYRUBF", "USDRUBF"})
        self.assertTrue(result["IMOEXF"][0]["warmup"])
        self.assertGreaterEqual(result["IMOEXF"][-1]["pooled_prior_observations"], 10)
        # All instruments sharing a week receive exactly the same FDM.
        by_week = {}
        for rows in result.values():
            for row in rows:
                by_week.setdefault(row["week"], set()).add(row["fdm"])
        self.assertTrue(all(len(values) == 1 for values in by_week.values()))

    def test_rejects_bad_weights_and_matrix(self):
        with self.assertRaises(ValueError):
            forecast_diversification_multiplier([[1.0, 0.2], [0.1, 1.0]], [0.5, 0.5])
        with self.assertRaises(ValueError):
            combine_forecasts({"a": 1.0}, {"a": 0.5}, 1.0)


if __name__ == "__main__":
    unittest.main()
