import unittest
from datetime import date, timedelta

from research.carver_moex.strategy_backtest import run_backtest


class StrategyBacktestTests(unittest.TestCase):
    def make_bars(self, closes):
        return [{
            "date": (date(2024, 1, 1) + timedelta(days=i)).isoformat(),
            "adjusted_open": float(v),
            "adjusted_high": float(v + 1),
            "adjusted_low": float(v - 1),
            "adjusted_close": float(v),
        } for i, v in enumerate(closes)]

    def test_requires_minimum_history(self):
        with self.assertRaises(ValueError):
            run_backtest({"bars": self.make_bars([100] * 20)})

    def test_rejects_duplicate_or_unsorted_dates(self):
        bars = self.make_bars([100 + i for i in range(110)])
        bars[4]["date"] = bars[3]["date"]
        with self.assertRaises(ValueError):
            run_backtest({"bars": bars})

    def test_returns_all_strategy_cost_scenarios(self):
        closes = [100 + i * 0.5 for i in range(130)]
        report = run_backtest({"bars": self.make_bars(closes)})
        self.assertEqual(report["status"], "preliminary_research_only")
        self.assertEqual(len(report["results"]), 24)
        self.assertEqual(
            {x["strategy"] for x in report["results"]},
            {"trend_20", "trend_60", "breakout_20", "mean_reversion_20"},
        )
        self.assertEqual(
            {x["cost_ticks_per_side"] for x in report["results"]},
            {0.5, 1.0, 2.0},
        )

    def test_costs_cannot_improve_net_pnl(self):
        bars = self.make_bars([100 + i * 0.25 for i in range(130)])
        report = run_backtest({"bars": bars})
        grouped = {}
        for row in report["results"]:
            grouped.setdefault(row["strategy"], []).append(row)
        for rows in grouped.values():
            rows.sort(key=lambda x: x["cost_ticks_per_side"])
            self.assertGreaterEqual(
                rows[0]["net_pnl_rub_per_contract"],
                rows[1]["net_pnl_rub_per_contract"],
            )
            self.assertGreaterEqual(
                rows[1]["net_pnl_rub_per_contract"],
                rows[2]["net_pnl_rub_per_contract"],
            )


if __name__ == "__main__":
    unittest.main()
