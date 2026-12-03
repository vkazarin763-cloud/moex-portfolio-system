import unittest
from scripts.price_action_research import signal_at, backtest, periods_for


def bars(n=150):
    out=[]
    price=100.0
    for i in range(n):
        op=price
        cl=price * (1.001 if i % 3 else 0.999)
        hi=max(op,cl)*1.003
        lo=min(op,cl)*0.997
        out.append({"date":f"2024-01-{(i%28)+1:02d}","open":op,"high":hi,"low":lo,"close":cl,"timeframe":"daily"})
        price=cl
    return out


class PriceActionResearchTests(unittest.TestCase):
    def test_signals_use_raw_ohlc_and_return_only_direction(self):
        rows=bars()
        for strategy in ("failed_range_breakout","range_expansion_breakout","opening_gap_fade",
                         "opening_gap_continuation","inside_bar_release","two_bar_swing_reversal",
                         "close_location_reversal","multi_bar_exhaustion"):
            self.assertIn(signal_at(rows, 50, strategy, True), (-1,0,1))

    def test_gap_strategies_are_disabled_on_hourly(self):
        rows=bars()
        self.assertEqual(signal_at(rows, 50, "opening_gap_fade", False), 0)
        self.assertEqual(signal_at(rows, 50, "opening_gap_continuation", False), 0)

    def test_backtest_is_flat_and_returns_metrics(self):
        rows=bars()
        result=backtest(rows,"multi_bar_exhaustion","LONG",50,140,10)
        self.assertIsNotNone(result)
        self.assertIn("max_drawdown_pct",result)
        self.assertEqual(result["cost_bps_per_side"],10)

    def test_periods_are_chronological_and_oos_is_separate(self):
        rows=[]
        from datetime import date, timedelta
        d=date(2021,1,1)
        for i in range(2200):
            day=d+timedelta(days=i)
            if day.weekday()<5:
                rows.append({"date":day.isoformat()})
        periods=periods_for(rows)
        self.assertIn("train",periods)
        self.assertIn("validation",periods)
        self.assertIn("untouched_test",periods)
        self.assertLessEqual(periods["train"][1],periods["validation"][0])
        self.assertLessEqual(periods["validation"][1],periods["untouched_test"][0])


if __name__ == "__main__":
    unittest.main()
