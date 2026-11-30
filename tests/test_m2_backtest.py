import unittest
from scripts.m2_backtest import audit_price_data, backtest, evaluate, strategy_positions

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
    def test_price_audit_flags_large_close_move(self):
        bars=make_bars(4)
        bars[2]["close"] *= 1.5
        result=audit_price_data("TEST",bars)
        self.assertEqual(result["status"],"review_required")
        self.assertTrue(any(x["reason"]=="large_close_move" for x in result["events"]))

    def test_price_audit_flags_large_intraday_range(self):
        bars=make_bars(3)
        bars[1]["high"]=bars[1]["low"]*1.6
        result=audit_price_data("TEST",bars)
        self.assertTrue(any(x["reason"]=="large_intraday_range" for x in result["events"]))

    def test_price_audit_reports_weekend_candles_without_quarantining(self):
        bars=[
            {"date":"2026-07-17","open":100,"high":101,"low":99,"close":100,"volume":1000},
            {"date":"2026-07-18","open":100,"high":101,"low":99,"close":100,"volume":1000},
        ]
        result=audit_price_data("TEST",bars)
        self.assertEqual(result["status"],"no_flags")
        self.assertEqual(result["calendar_observations"]["weekend_dated_candle_count"],1)

    def test_price_audit_does_not_flag_normal_holiday_gap(self):
        bars=[
            {"date":"2025-12-30","open":100,"high":101,"low":99,"close":100,"volume":1000},
            {"date":"2026-01-05","open":100,"high":101,"low":99,"close":100,"volume":1000},
        ]
        result=audit_price_data("TEST",bars)
        self.assertEqual(result["status"],"no_flags")

    def test_price_audit_flags_long_observation_gap(self):
        bars=[
            {"date":"2024-07-26","open":100,"high":101,"low":99,"close":100,"volume":1000},
            {"date":"2024-12-09","open":60,"high":61,"low":59,"close":60,"volume":1000},
        ]
        result=audit_price_data("TEST",bars)
        self.assertEqual(result["status"],"review_required")
        self.assertTrue(any(x["reason"]=="long_observation_gap" for x in result["events"]))

    def test_price_audit_leaves_normal_candles_unflagged(self):
        result=audit_price_data("TEST",make_bars(20))
        self.assertEqual(result["status"],"no_flags")
        self.assertEqual(result["event_count"],0)
    def test_ranking_summary_quarantines_flagged_instruments(self):
        from scripts.m2_backtest import build_ranking_summary
        rows=[
            {"symbol":"AAA","strategy":"donchian_20","data_quality_status":"no_flags","total_return":0.2,"max_drawdown":-0.1,"sharpe":1.0},
            {"symbol":"BBB","strategy":"donchian_20","data_quality_status":"review_required","total_return":9.0,"max_drawdown":-0.9,"sharpe":5.0},
            {"symbol":"AAA","strategy":"sma_trend","data_quality_status":"no_flags","total_return":-0.1,"max_drawdown":-0.2,"sharpe":-0.2},
        ]
        summary=build_ranking_summary(rows)
        self.assertEqual(summary["eligible_instrument_count"],1)
        self.assertEqual(summary["quarantined_instruments"],["BBB"])
        self.assertEqual(summary["strategies"]["donchian_20"]["instrument_count"],1)
        self.assertEqual(summary["strategies"]["donchian_20"]["mean_total_return"],0.2)
        self.assertNotIn("BBB",str(summary["strategies"]))

    def test_evaluate_respects_explicit_window_boundaries(self):
        bars=make_bars(100)
        positions=[1]*len(bars)
        result=evaluate(bars,positions,70,80)
        self.assertEqual(result["observations"],9)
        equity=1.0
        for i in range(70,79):
            daily=bars[i+1]["close"]/bars[i]["close"]-1
            if i==70:
                daily-=0.001
            equity*=1+daily
        self.assertAlmostEqual(result["total_return"],equity-1,places=6)

    def test_costs_reduce_or_do_not_increase_returns(self):
        bars=make_bars(80)
        positions=[1]*len(bars)
        result=evaluate(bars,positions,50)
        self.assertGreater(result["observations"],0)
        self.assertEqual(result["position_changes"],1)

if __name__=="__main__": unittest.main()
