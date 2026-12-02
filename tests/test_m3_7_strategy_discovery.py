import unittest
from scripts.m3_7_strategy_discovery import score_candidate, build_targets, buy_hold_step, CANDIDATES


class M37StrategyDiscoveryTests(unittest.TestCase):
    def make_bars(self, closes):
        return [{"date": f"2025-01-{i+1:02d}", "close": float(x)} for i,x in enumerate(closes)]

    def test_candidate_registry_has_nine_distinct_rules(self):
        self.assertEqual(len(CANDIDATES), 9)
        self.assertEqual(len(set(CANDIDATES)), 9)

    def test_momentum_requires_positive_trend(self):
        bars=self.make_bars([100+i for i in range(65)])
        self.assertIsNotNone(score_candidate(bars,64,"momentum_60"))
        falling=self.make_bars([200-i for i in range(65)])
        self.assertIsNone(score_candidate(falling,64,"momentum_60"))

    def test_donchian_uses_prior_high_and_not_current_close(self):
        bars=self.make_bars([100+i for i in range(30)])
        self.assertIsNotNone(score_candidate(bars,29,"donchian_20"))
        flat=self.make_bars([100]*30)
        self.assertIsNone(score_candidate(flat,29,"donchian_20"))

    def test_targets_are_long_only_and_capped(self):
        bars={"A":self.make_bars([100+i for i in range(130)]),
              "B":self.make_bars([100+i*0.5 for i in range(130)])}
        indexes={s:{b["date"]:i for i,b in enumerate(v)} for s,v in bars.items()}
        day=bars["A"][-1]["date"]
        target=build_targets(bars,["A","B"],indexes,day,"momentum_60")
        self.assertTrue(all(w>0 for w in target.values()))
        self.assertTrue(all(w<=0.10 for w in target.values()))
        self.assertLessEqual(len(target),10)

    def test_buy_and_hold_weights_drift_without_rebalancing(self):
        result, weights = buy_hold_step({"A": 0.5, "B": 0.5}, {"A": 0.10, "B": 0.0})
        self.assertAlmostEqual(result, 0.05)
        self.assertAlmostEqual(weights["A"], 0.55 / 1.05)
        self.assertAlmostEqual(weights["B"], 0.50 / 1.05)

    def test_mean_reversion_detects_deep_negative_zscore(self):
        bars=self.make_bars([100.0]*25+[80.0])
        self.assertIsNotNone(score_candidate(bars,25,"mean_reversion_20"))


if __name__=="__main__":
    unittest.main()
