import unittest

from scripts.market_structure_trade_audit import summarize, grouped_metrics


class FalseBreakdownTradeAuditTests(unittest.TestCase):
    def test_cost_is_deducted_per_completed_trade(self):
        trades = [{"gross_return": 0.01}, {"gross_return": -0.002}]
        result = summarize(trades, 30)
        self.assertEqual(result["trades"], 2)
        self.assertAlmostEqual(result["mean_net_bps"], 10.0)
        self.assertAlmostEqual(result["median_net_bps"], 10.0)

    def test_empty_sample_is_explicit(self):
        self.assertEqual(summarize([], 30)["trades"], 0)
        self.assertIsNone(summarize([], 30)["mean_net_bps"])

    def test_grouping_by_year(self):
        trades = [
            {"entry_date": "2025-01-02", "gross_return": 0.01},
            {"entry_date": "2026-01-02", "gross_return": 0.02},
        ]
        result = grouped_metrics(trades, 30, lambda t: t["entry_date"][:4])
        self.assertEqual(set(result), {"2025", "2026"})
        self.assertEqual(result["2025"]["trades"], 1)


if __name__ == "__main__":
    unittest.main()
