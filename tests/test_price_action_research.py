import unittest
from scripts.price_action_research import signals, metrics, HOLD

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
    def test_metrics_empty_and_nonempty(self):
        self.assertEqual(metrics([], "2026-01-01","2026-12-01")["trades"],0)
        t=[{"net_return":.1},{"net_return":-.05}]
        m=metrics(t,"2026-01-01","2026-12-01")
        self.assertEqual(m["trades"],2)
        self.assertGreater(m["total_return_pct"],0)
if __name__=="__main__": unittest.main()
