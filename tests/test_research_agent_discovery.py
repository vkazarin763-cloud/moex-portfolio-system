import unittest
from research_agents.discovery import _daily_trigger


class DiscoveryTriggerTests(unittest.TestCase):
    def test_daily_breakout_generates_long_trigger(self):
        bars = []
        for i in range(25):
            close = 100 + i * 0.1
            bars.append({"open": close - .1, "high": close + .2,
                         "low": close - .2, "close": close})
        bars[-1].update({"close": 104, "high": 104.2})
        result = _daily_trigger(bars)
        self.assertEqual(result["direction"], "LONG")
        self.assertEqual(result["trigger"], "D1_20_BAR_BREAKOUT")

    def test_daily_breakdown_generates_short_trigger(self):
        bars = []
        for i in range(25):
            close = 100 - i * .1
            bars.append({"open": close + .1, "high": close + .2,
                         "low": close - .2, "close": close})
        bars[-1].update({"close": 96, "low": 95.8})
        result = _daily_trigger(bars)
        self.assertEqual(result["direction"], "SHORT")
        self.assertEqual(result["trigger"], "D1_20_BAR_BREAKDOWN")

    def test_insufficient_daily_history_has_no_trigger(self):
        self.assertIsNone(_daily_trigger([]))
        self.assertIsNone(_daily_trigger([{"close": 1, "high": 1, "low": 1}] * 21))


if __name__ == "__main__":
    unittest.main()
