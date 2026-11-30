import unittest
from datetime import date, timedelta
from scripts.m3_portfolio import calc_metrics, common_panel, run_portfolio, target_weights


def make_histories():
    histories = {}
    for j, symbol in enumerate(("AAA", "BBB", "CCC")):
        bars = []
        start = date(2024, 1, 1)
        for i in range(600):
            close = 100 + i * (0.12 + j * 0.01) + max(0, i - 30) * 1.0 + (i % 5) * 0.03
            bars.append({"date": (start + timedelta(days=i)).isoformat(),
                         "open": close, "high": close + 0.5, "low": close - 0.5,
                         "close": close, "volume": 1000})
        histories[symbol] = bars
    return histories


class M3PortfolioTests(unittest.TestCase):
    def test_metrics_include_drawdown_and_turnover(self):
        m = calc_metrics([0.01, -0.02, 0.01], [0.2, 0.1, 0.0], [1, 2, 1])
        self.assertEqual(m["observations"], 3)
        self.assertLess(m["max_drawdown"], 0)
        self.assertGreater(m["average_daily_turnover"], 0)

    def test_common_panel_uses_intersection_not_forward_fill(self):
        h = make_histories()
        h["CCC"] = h["CCC"][1:]
        dates, _ = common_panel(h)
        self.assertEqual(len(dates), 599)

    def test_portfolio_simulation_has_benchmark_and_daily_rows(self):
        result = run_portfolio(make_histories())
        self.assertEqual(result["diversification"]["instruments"], 3)
        self.assertEqual(result["calendar"]["common_dates"], 600)
        self.assertEqual(result["portfolio"]["observations"], 599)
        self.assertEqual(len(result["daily"]), 599)
        self.assertIn("sharpe", result["equal_weight_buy_hold_benchmark"])

    def test_weights_never_exceed_ten_percent_per_instrument(self):
        h = make_histories()
        idx = {s: {b["date"]: i for i, b in enumerate(v)} for s, v in h.items()}
        w = target_weights(sorted(h), h, idx, h["AAA"][100]["date"])
        self.assertTrue(w, "synthetic breakout should create long holdings")
        self.assertTrue(all(x <= 0.10 for x in w.values()))
        self.assertLessEqual(len(w), 10)
        self.assertLessEqual(sum(w.values()), 1.0)


if __name__ == "__main__":
    unittest.main()
