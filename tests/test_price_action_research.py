import unittest
from scripts.price_action_research import signals, metrics, trades_for, HOLD

class PriceActionResearchTests(unittest.TestCase):
    def bars(self):
        return [{"date":f"2026-01-{i+1:02d}","open":100.0,"high":101.0+i*.1,
                 "low":99.0-i*.1,"close":100.0+i*.05} for i in range(40)]
    def test_all_eight_have_fixed_holding_rules(self):
        self.assertEqual(len(HOLD),8)
        self.assertTrue(all(v>0 for v in HOLD.values()))
    def test_signals_are_causal_length_and_none_when_no_setup(self):
        rows=self.bars()
        for sid in ("failed_range_breakout","range_expansion_breakout","opening_gap_fade",
                    "opening_gap_continuation","inside_bar_release","two_bar_swing_reversal",
                    "close_location_reversal","multi_bar_exhaustion"):
            result=signals(rows,sid)
            self.assertEqual(len(result),len(rows))
            self.assertIsNone(result[0])
    def test_metrics_empty_and_mark_to_market_drawdown(self):
        self.assertEqual(metrics([], "2026-01-01","2026-12-01")["trades"],0)
        t=[{"net_return":.08,"equity_returns":[-.20,.35]}]
        m=metrics(t,"2026-01-01","2026-12-01")
        self.assertEqual(m["trades"],1)
        self.assertAlmostEqual(m["max_drawdown_pct"],-20.0,places=6)
        self.assertAlmostEqual(m["max_single_trade_loss_pct"],8.0,places=6)

    def test_trade_exit_is_clamped_to_period_end(self):
        rows=[{"date":f"2026-01-{i:02d}","open":100.0,"high":101.0,"low":99.0,"close":100.0}
              for i in range(1,11)]
        sigs=[None]*len(rows)
        sigs[3]={"direction":1,"stop":90.0}
        sigs[5]={"direction":1,"stop":90.0}
        result=trades_for(rows,sigs,"two_bar_swing_reversal",1,10,"2026-01-01","2026-01-06")
        self.assertEqual(len(result),1)
        self.assertLessEqual(result[0]["exit_date"],"2026-01-06")
if __name__=="__main__": unittest.main()
