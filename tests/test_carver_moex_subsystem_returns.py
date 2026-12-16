import unittest

from research.carver_moex.carver_subsystem_returns import (
    robust_percentage_volatility,
    build_instrument_subsystem_returns,
    correlation_matrix,
)


class CarverSubsystemReturnTests(unittest.TestCase):
    def test_percentage_volatility_is_causal_and_has_warmup(self):
        closes = [100.0 + i * 0.2 + 0.001 * i * i for i in range(140)]
        vol = robust_percentage_volatility(closes)
        self.assertIsNone(vol[0])
        self.assertIsNone(vol[8])
        self.assertIsNotNone(vol[10])
        extended = robust_percentage_volatility(closes + [closes[-1] * 1.01])
        self.assertEqual(vol[:-1], extended[:-2])

    def test_one_rub_risk_position_uses_lagged_forecast_and_fdm(self):
        bars = [
            {"begin": f"2025-01-{i:02d}", "close": 100.0 + i * 0.1}
            for i in range(1, 21)
        ]
        history = [
            {"date": row["begin"][:10], "combined_forecast": 10.0}
            for row in bars
        ]
        report = {
            "history": history,
            "weekly_pooled_fdm": [
                {"date": "2025-01-05", "fdm": 1.5},
                {"date": "2025-01-12", "fdm": 1.8},
            ],
        }
        funding = {row["begin"][:10]: 0.0 for row in bars}
        result = build_instrument_subsystem_returns(
            "TESTF", bars,
            {"MINSTEP": 0.01, "STEPPRICE": 1.0, "LOTVOLUME": 10},
            funding, report, funding_start="2025-01-01",
            cost_ticks_per_side=0.0,
        )
        self.assertTrue(result["history"])
        # 2025-01-06 may only use FDM published on Jan 5, not Jan 12.
        first = next(row for row in result["history"] if row["date"] == "2025-01-12")
        self.assertEqual(first["fdm_lagged"], 1.5)
        self.assertEqual(first["combined_forecast"], 15.0)
        self.assertFalse(result["positions_are_executable_contracts"])

    def test_forecast_lag_must_be_at_least_one_session(self):
        with self.assertRaises(ValueError):
            build_instrument_subsystem_returns(
                "TESTF", [], {}, {}, {},
                funding_start="2025-01-01",
                forecast_lag_sessions=0,
            )

    def test_correlation_matrix_uses_aligned_dates(self):
        data = {
            "A": {"d1": 1.0, "d2": 2.0, "d3": 3.0},
            "B": {"d1": 2.0, "d2": 4.0, "d3": 6.0},
        }
        result = correlation_matrix(data, minimum_observations=3)
        self.assertEqual(result["observation_counts"]["A"]["B"], 3)
        self.assertEqual(result["correlations"]["A"]["B"], 1.0)

    def test_correlation_is_none_when_too_few_common_observations(self):
        data = {"A": {"d1": 1.0}, "B": {"d1": 2.0}}
        result = correlation_matrix(data, minimum_observations=2)
        self.assertIsNone(result["correlations"]["A"]["B"])



