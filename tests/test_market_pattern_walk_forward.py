import unittest
from scripts.market_pattern_walk_forward import build_period_trades, trade_stats, symbol_stability

class WalkForwardAuditTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{
            "date": f"2026-01-{i+1:02d}", "open": 100.0 + i,
            "high": 102.0 + i, "low": 99.0 + i,
            "close": 101.0 + i, "volume": 1000.0,
        } for i in range(30)]
        self.histories = {"AAA": self.rows}
        self.lookup = {"AAA": {r["date"]: {"x": {}} for r in self.rows}}
        self.candidate = {"direction_value": 1, "conditions": []}

    def test_next_open_and_hth_close_with_nonoverlap(self):
        trades = build_period_trades(self.histories, self.lookup, 3, self.candidate,
                                     "2026-01-01", "2026-01-30")
        self.assertEqual(trades[0]["entry_date"], self.rows[21]["date"])
        self.assertEqual(trades[0]["exit_date"], self.rows[23]["date"])
        self.assertEqual(len(trades), 2)

    def test_trade_must_exit_inside_test_period(self):
        trades = build_period_trades(self.histories, self.lookup, 3, self.candidate,
                                     "2026-01-21", "2026-01-23")
        self.assertEqual(trades, [])

    def test_costs_and_symbol_stability(self):
        trades = [
            {"symbol": "AAA", "gross_return": 0.02, "entry_date": "2026-01-01", "exit_date": "2026-01-02"},
            {"symbol": "AAA", "gross_return": -0.01, "entry_date": "2026-01-03", "exit_date": "2026-01-04"},
            {"symbol": "AAA", "gross_return": 0.01, "entry_date": "2026-01-05", "exit_date": "2026-01-06"},
        ]
        result = trade_stats(trades, 30)
        self.assertEqual(result["trades"], 3)
        self.assertAlmostEqual(result["mean_net_bps"], 36.6666667, places=4)
        self.assertEqual(symbol_stability(trades, 30)["positive_instruments_at_least_3_trades"], 1)

if __name__ == "__main__":
    unittest.main()
