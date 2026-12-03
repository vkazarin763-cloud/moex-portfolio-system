import unittest
from scripts.daily_strategy_discovery import select_symbols, deposit_metrics, calc_metrics


class DailyStrategyDiscoveryTests(unittest.TestCase):
    def test_momentum_selects_positive_leaders(self):
        closes = {"A": [100.0] * 61, "B": [100.0 + i for i in range(61)],
                  "C": [100.0 - i * 0.5 for i in range(61)]}
        highs = {k: list(v) for k, v in closes.items()}
        self.assertEqual(select_symbols(closes, highs, 60, "momentum_60"), ["B"])

    def test_mean_reversion_selects_weakest_recent_return(self):
        closes = {"A": [100.0] * 21, "B": [100.0 + i for i in range(21)],
                  "C": [100.0 - i for i in range(21)]}
        highs = {k: list(v) for k, v in closes.items()}
        self.assertEqual(select_symbols(closes, highs, 20, "mean_reversion_20"), ["C", "A", "B"])

    def test_deposit_hurdle_compounds_over_actual_elapsed_days(self):
        result = deposit_metrics("2024-01-01", "2025-01-01", 0.10)
        self.assertAlmostEqual(result["total_return_pct"], 10.02, places=2)

    def test_metrics_report_drawdown(self):
        result = calc_metrics([0.10, -0.20, 0.10], "2024-01-01", "2025-01-01")
        self.assertLess(result["max_drawdown_pct"], 0)
        self.assertEqual(result["observations"], 3)


if __name__ == "__main__":
    unittest.main()
