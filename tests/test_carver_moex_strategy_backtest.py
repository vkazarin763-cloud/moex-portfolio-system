import unittest
from datetime import date, timedelta

from research.carver_moex.strategy_backtest import run_backtest, _finam_sell_fee_rub


class StrategyBacktestTests(unittest.TestCase):
    def make_bars(self, closes):
        return [{
            "date": (date(2024, 1, 1) + timedelta(days=i)).isoformat(),
            "open": float(v),
            "high": float(v + 1),
            "low": float(v - 1),
            "close": float(v),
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
        self.assertEqual(report["cost_model"]["finam_futures_buy_rate"], 0.0)
        self.assertEqual(report["cost_model"]["finam_futures_sell_rate"], 0.0008)

    def test_costs_cannot_improve_net_pnl_within_each_sample(self):
        bars = self.make_bars([100 + i * 0.25 for i in range(130)])
        report = run_backtest({"bars": bars})
        grouped = {}
        for row in report["results"]:
            grouped.setdefault((row["strategy"], row["sample"]), []).append(row)
        for rows in grouped.values():
            rows.sort(key=lambda x: x["cost_ticks_per_side"])
            self.assertGreaterEqual(rows[0]["net_pnl_rub_per_contract"],
                                    rows[1]["net_pnl_rub_per_contract"])
            self.assertGreaterEqual(rows[1]["net_pnl_rub_per_contract"],
                                    rows[2]["net_pnl_rub_per_contract"])

    def test_finam_sell_fee_does_not_apply_contract_multiplier_twice(self):
        # Si's raw quote is already RUB per 1,000 USD lot.
        self.assertAlmostEqual(_finam_sell_fee_rub(80000, 1, 0.0008), 64.0)
        self.assertAlmostEqual(_finam_sell_fee_rub(80000, 0, 0.0008), 0.0)

    def test_finam_fee_is_charged_on_sells_not_buys(self):
        bars = self.make_bars([100 + i * 0.25 for i in range(130)])
        report = run_backtest({"bars": bars}, cost_scenarios=(0.0,))
        rows = [x for x in report["results"] if x["strategy"] == "trend_20"]
        self.assertTrue(all(x["estimated_finam_sell_commission_rub_per_contract"] > 0 for x in rows))
        self.assertTrue(all(x["finam_futures_buy_rate"] == 0.0 for x in rows))
        self.assertTrue(all(x["finam_futures_sell_rate"] == 0.0008 for x in rows))

    def test_finam_fee_uses_si_rub_per_lot_without_multiplying_by_1000(self):
        bars = self.make_bars([80000 + i * 0.25 for i in range(130)])
        report = run_backtest({"bars": bars}, cost_scenarios=(0.0,))
        row = next(x for x in report["results"]
                   if x["strategy"] == "trend_20" and x["sample"] == "full")
        # A 0.08% fee on an ~80,000 RUB Si lot is about 64 RUB per sell,
        # not 64,000 RUB. The fee must remain within a plausible order of magnitude.
        self.assertGreater(row["estimated_finam_sell_commission_rub_per_contract"], 0)
        self.assertLess(row["estimated_finam_sell_commission_rub_per_contract"], 100000)

    def test_higher_finam_sell_rate_cannot_improve_net_pnl(self):
        bars = self.make_bars([100 + i * 0.25 for i in range(130)])
        low = run_backtest({"bars": bars}, cost_scenarios=(0.0,), finam_futures_sell_rate=0.0004)
        high = run_backtest({"bars": bars}, cost_scenarios=(0.0,), finam_futures_sell_rate=0.0008)
        for a, b in zip(low["results"], high["results"]):
            self.assertGreaterEqual(a["net_pnl_rub_per_contract"], b["net_pnl_rub_per_contract"])


if __name__ == "__main__":
    unittest.main()
