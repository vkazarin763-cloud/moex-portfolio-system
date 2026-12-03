import unittest
from scripts.market_breadth_batch_e04 import build_market_series, detect_signals, build_trades

class BreadthBatchE04Tests(unittest.TestCase):
    def test_market_series_uses_available_cross_section(self):
        histories={}
        for i in range(10):
            histories[f"S{i}"]=[
                {"date":"2024-01-01","close":"100","open":"100"},
                {"date":"2024-01-02","close":str(101 if i<7 else 99),"open":"100"}]
        dates,proxy,breadth,counts=build_market_series(histories)
        self.assertEqual(dates,["2024-01-02"])
        self.assertEqual(breadth["2024-01-02"],0.7)
        self.assertEqual(counts["2024-01-02"],10)

    def test_bullish_and_bearish_thrust_direction(self):
        dates=[f"2024-01-{i:02d}" for i in range(1,5)]
        proxy={d:0.0 for d in dates}
        breadth=dict(zip(dates,[0.2,0.4,0.8,0.2]))
        signals=detect_signals(dates,proxy,breadth)
        self.assertTrue(any(x["date"]==dates[2] and x["direction"]==1 for x in signals["E04A_breadth_thrust"]))
        self.assertTrue(any(x["date"]==dates[3] and x["direction"]==-1 for x in signals["E04A_breadth_thrust"]))

    def test_divergence_is_reversal_direction(self):
        dates=[f"2024-01-{i:02d}" for i in range(1,22)]
        proxy={d:float(i) for i,d in enumerate(dates)}
        breadth={d:0.4 for d in dates}
        signals=detect_signals(dates,proxy,breadth)
        self.assertTrue(any(x["date"]==dates[-1] and x["direction"]==-1 for x in signals["E04B_breadth_price_divergence"]))

    def test_next_open_entry_and_horizon_exit(self):
        histories={"AAA":[
            {"date":f"2024-01-{i:02d}","open":"100","close":str(100+i)} for i in range(1,8)]}
        events={"E04A_breadth_thrust":[{"date":"2024-01-02","direction":1,"event":"bullish_thrust"}],
                "E04B_breadth_price_divergence":[]}
        trades=build_trades(histories,events,2)["E04A_breadth_thrust"]
        self.assertEqual(len(trades),1)
        self.assertEqual(trades[0]["entry_date"],"2024-01-03")
        self.assertEqual(trades[0]["exit_date"],"2024-01-04")
        self.assertEqual(trades[0]["direction"],"LONG")

if __name__=="__main__": unittest.main()
