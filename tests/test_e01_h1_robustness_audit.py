import unittest
from scripts.e01_h1_robustness_audit import build_items, make_trades, audit

class E01RobustnessTests(unittest.TestCase):
    def histories(self):
        closes=[100,101,102,103,104,105,106,107,108]
        rows=[]
        for i,c in enumerate(closes):
            op=c*1.03 if i==7 else c
            rows.append({"date":f"2024-01-{i+1:02d}","open":op,"close":c*1.01})
        return {"AAA":rows}

    def test_per_symbol_threshold_uses_only_training_observations(self):
        items,pooled,per_symbol,counts,total=build_items(self.histories())
        self.assertEqual(total,8)
        self.assertNotIn("AAA",per_symbol)  # fewer than minimum 100

    def test_delayed_entries_do_not_fill_at_signal_open(self):
        items,pooled,per_symbol,counts,total=build_items(self.histories())
        thresholds={"pooled_q80":0.0}
        close_trades=make_trades(items,thresholds,"pooled","signal_close")
        next_trades=make_trades(items,thresholds,"pooled","next_open")
        self.assertEqual(close_trades[0]["entry_date"],"2024-01-07")
        self.assertEqual(next_trades[0]["entry_date"],"2024-01-08")

    def test_cost_stress_extends_to_100bps(self):
        items,pooled,per_symbol,counts,total=build_items(self.histories())
        trades=make_trades(items,{"pooled_q80":0.0},"pooled","opening_price_baseline")
        stats=audit(trades)
        self.assertIn("100",stats["train"]["costs_bps"])

if __name__=="__main__": unittest.main()
