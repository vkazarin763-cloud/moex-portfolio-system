import unittest

from signal_hub.trade_plan_research import research_trade_plan_methods


class TradePlanResearchTests(unittest.TestCase):
    def setUp(self):
        self.bars = []
        price = 100.0
        for i in range(90):
            opening = price
            close = price + (0.18 if i % 3 else -0.04)
            self.bars.append({
                "open": opening, "high": max(opening, close) + 0.45,
                "low": min(opening, close) - 0.35, "close": close,
            })
            price = close

    def test_walk_forward_compares_all_entry_and_stop_variants(self):
        result = research_trade_plan_methods(self.bars, "LONG")
        self.assertTrue(result["available"], result)
        self.assertEqual(result["mode"], "shadow_walk_forward_h1")
        self.assertEqual(result["historical_samples"], 46)
        self.assertIn("close|structural", result["methods"])
        self.assertIn("close|atr_1_5", result["methods"])
        self.assertIn("close|combined", result["methods"])
        self.assertIn("pullback_0_25_atr|combined", result["methods"])
        self.assertIn("breakout_0_10_atr|combined", result["methods"])
        for metrics in result["methods"].values():
            if metrics["trades"]:
                self.assertIsNotNone(metrics["average_r"])

    def test_finam_nested_ohlc_values_are_supported(self):
        finam_bars = [
            {key: {"value": value} for key, value in bar.items()}
            for bar in self.bars
        ]
        result = research_trade_plan_methods(finam_bars, "LONG")
        self.assertTrue(result["available"], result)
        self.assertEqual(result["valid_h1_bars"], len(self.bars))
        self.assertEqual(result["historical_samples"], 46)

    def test_invalid_nested_ohlc_value_is_rejected(self):
        finam_bars = [
            {key: {"value": value} for key, value in bar.items()}
            for bar in self.bars
        ]
        finam_bars[0]["open"] = {"unexpected": 100}
        result = research_trade_plan_methods(finam_bars, "LONG")
        self.assertEqual(result["valid_h1_bars"], len(self.bars) - 1)

    def test_short_side_is_supported(self):
        result = research_trade_plan_methods(self.bars, "SHORT")
        self.assertEqual(result["direction"], "SHORT")
        self.assertTrue(result["methods"])

    def test_insufficient_history_fails_closed(self):
        result = research_trade_plan_methods(self.bars[:20], "LONG")
        self.assertFalse(result["available"])
        self.assertIn("insufficient", result["reason"])

    def test_invalid_direction_fails_closed(self):
        result = research_trade_plan_methods(self.bars, "FLAT")
        self.assertFalse(result["available"])
        self.assertIn("direction", result["reason"])


if __name__ == "__main__":
    unittest.main()
