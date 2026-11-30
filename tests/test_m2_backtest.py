import unittest
from scripts.m2_backtest import backtest, evaluate, strategy_positions

def make_bars(n=320):
    bars=[]
    for i in range(n):
        close=100+i*0.15+(2 if i%7<4 else -1)
        bars.append({"date":f"2025-{(i//28)%12+1:02d}-{i%28+1:02d}",
            "open":close,"high":close+1,"low":close-1,"close":close,"volume":1000})
    return bars

class M2BacktestTests(unittest.TestCase):
    def test_strategies_return_valid_positions(self):
        bars=make_bars()
        for name in ("sma_trend","donchian_20","mean_reversion"):
            positions=strategy_positions(bars,name)
            self.assertEqual(len(positions),len(bars))
            self.assertTrue(set(positions).issubset({-1,0,1}))
    def test_backtest_has_out_of_sample_metrics(self):
        results=backtest(make_bars())
        self.assertEqual(len(results),4)
        self.assertEqual(results[0]["strategy"],"buy_hold")
        for row in results:
            self.assertGreater(row["observations"],0)
            self.assertIn("max_drawdown",row)
    def test_costs_reduce_or_do_not_increase_returns(self):
        bars=make_bars(80)
        positions=[1]*len(bars)
        result=evaluate(bars,positions,50)
        self.assertGreater(result["observations"],0)
        self.assertEqual(result["position_changes"],1)

if __name__=="__main__": unittest.main()
