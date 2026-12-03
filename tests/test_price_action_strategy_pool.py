import json
import unittest
from pathlib import Path

class PriceActionPoolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = json.loads(Path("config/price_action_strategy_pool.json").read_text(encoding="utf-8"))

    def test_pool_has_distinct_registered_families(self):
        strategies = self.pool["strategies"]
        self.assertGreaterEqual(len(strategies), 8)
        ids = [x["id"] for x in strategies]
        self.assertEqual(len(ids), len(set(ids)))
        families = {x["family"] for x in strategies}
        self.assertGreaterEqual(len(families), 6)

    def test_no_indicator_inputs(self):
        rules = self.pool["constraints"]
        self.assertFalse(rules["indicators_allowed"])
        self.assertEqual(set(rules["inputs"]), {"open", "high", "low", "close"})
        forbidden = ("ema", "sma", "rsi", "macd", "adx", "atr", "bollinger")
        serialized = json.dumps(self.pool, ensure_ascii=False).lower()
        # Indicator names may occur in explanatory constraints, never in signal definitions.
        for strategy in self.pool["strategies"]:
            signal_text = (strategy["long"] + " " + strategy["short"]).lower()
            self.assertFalse(any(name in signal_text for name in forbidden))

    def test_every_strategy_has_both_directions_and_risk(self):
        for strategy in self.pool["strategies"]:
            self.assertTrue(strategy["long"])
            self.assertTrue(strategy["short"])
            self.assertTrue(strategy["invalidation"])
            self.assertTrue(strategy["exit"])

    def test_oos_and_cost_stress_are_mandatory(self):
        protocol = self.pool["evaluation_protocol"]
        self.assertIn("untouched_test", protocol["stages"])
        self.assertIn("Results remain viable under 20 bps per side cost sensitivity", protocol["pass_conditions"])
        self.assertEqual(self.pool["constraints"]["target_annualized_net_return_pct"], 15)

if __name__ == "__main__":
    unittest.main()
