import unittest
from scripts.frozen_signal_portfolio import max_drawdown, simulate_period

class PortfolioTests(unittest.TestCase):
    def test_drawdown(self):
        self.assertAlmostEqual(max_drawdown([1.0, 1.2, 0.9, 1.1]), -0.25)

    def test_long_and_short_mark_to_market(self):
        histories = {
            "AAA": [
                {"date":"2025-01-02","open":100.0,"close":100.0},
                {"date":"2025-01-03","open":100.0,"close":110.0},
                {"date":"2025-01-06","open":110.0,"close":110.0},
            ],
            "BBB": [
                {"date":"2025-01-02","open":100.0,"close":100.0},
                {"date":"2025-01-03","open":100.0,"close":90.0},
                {"date":"2025-01-06","open":90.0,"close":90.0},
            ],
        }
        signals = [
            {"strategy":"a","symbol":"AAA","signal_date":"2025-01-02","entry_date":"2025-01-03","exit_date":"2025-01-06","direction":1},
            {"strategy":"b","symbol":"BBB","signal_date":"2025-01-02","entry_date":"2025-01-03","exit_date":"2025-01-06","direction":-1},
        ]
        result = simulate_period(histories, signals, "2025-01-02", "2025-01-06", 0)
        self.assertGreater(result["final_nav"], 1.0)
        self.assertEqual(result["max_positions_observed"], 2)

    def test_capacity_limit(self):
        dates = ["2025-01-02","2025-01-03","2025-01-06"]
        histories = {f"S{i}":[{"date":d,"open":100.0,"close":100.0} for d in dates] for i in range(7)}
        signals = [{"strategy":"x","symbol":f"S{i}","signal_date":dates[0],"entry_date":dates[1],
                    "exit_date":dates[2],"direction":1} for i in range(7)]
        result = simulate_period(histories, signals, dates[0], dates[2], 0)
        self.assertLessEqual(result["max_positions_observed"], 5)
        self.assertEqual(result["capacity_skips"], 2)
        self.assertEqual(result["trades_entered"], 5)
        self.assertGreaterEqual(result["minimum_cash"], -1e-12)

if __name__ == "__main__":
    unittest.main()
