import unittest
from scripts.market_pattern_trade_backtest import build_trades, summarize_trades

class EventDrivenBacktestTests(unittest.TestCase):
    def setUp(self):
        self.rows = []
        for i in range(30):
            self.rows.append({
                "date": f"2026-01-{i+1:02d}",
                "open": 100.0 + i, "high": 102.0 + i,
                "low": 99.0 + i, "close": 101.0 + i,
                "volume": 1000.0,
            })

    def test_entry_next_open_exit_after_h_sessions(self):
        candidate = {"direction_value": 1, "direction": "LONG", "conditions": []}
        trades = build_trades(self.rows, "AAA", 3, candidate)
        self.assertTrue(trades)
        self.assertEqual(trades[0]["entry_date"], self.rows[21]["date"])
        self.assertEqual(trades[0]["exit_date"], self.rows[23]["date"])

    def test_short_pnl_is_inverse_of_long(self):
        long = {"direction_value": 1, "direction": "LONG", "conditions": []}
        short = {"direction_value": -1, "direction": "SHORT", "conditions": []}
        a = build_trades(self.rows, "AAA", 1, long)[0]
        b = build_trades(self.rows, "AAA", 1, short)[0]
        self.assertAlmostEqual(a["gross_return"], -b["gross_return"])

    def test_costs_and_metrics(self):
        trades = [
            {"gross_return": 0.02, "entry_date": "2026-01-01", "exit_date": "2026-01-02"},
            {"gross_return": -0.01, "entry_date": "2026-01-03", "exit_date": "2026-01-04"},
        ]
        result = summarize_trades(trades, 30)
        self.assertEqual(result["trades"], 2)
        self.assertAlmostEqual(result["mean_net_bps"], 350.0)

if __name__ == "__main__":
    unittest.main()
