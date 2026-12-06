import unittest
from datetime import datetime, timedelta, timezone

from signal_hub.technical_confirmation import analyze_technical_confirmation, calculate_atr_targets


class TechnicalConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)

    def bars(self, count, *, interval, rising=True):
        result = []
        start = self.now - interval * count
        for index in range(count):
            stamp = start + interval * index
            price = 100.0 + index if rising else 200.0 - index
            result.append({
                "timestamp": stamp.isoformat(),
                "open": {"value": str(price - 0.1 if rising else price + 0.1)},
                "high": {"value": str(price + 0.5 if rising else price + 0.2)},
                "low": {"value": str(price - 0.2 if rising else price - 0.5)},
                "close": {"value": str(price)},
                "volume": {"value": "100"},
                "is_data_snapshot": False,
            })
        return result

    def test_uptrend_confirms_long_on_h1_and_daily(self):
        h1 = self.bars(80, interval=timedelta(hours=1), rising=True)
        daily = self.bars(80, interval=timedelta(days=1), rising=True)
        result = analyze_technical_confirmation(h1, daily, "LONG", now=self.now)
        self.assertTrue(result["h1_confirmed"])
        self.assertTrue(result["trend_confirmed"])

    def test_downtrend_confirms_short_on_h1_and_daily(self):
        h1 = self.bars(80, interval=timedelta(hours=1), rising=False)
        daily = self.bars(80, interval=timedelta(days=1), rising=False)
        result = analyze_technical_confirmation(h1, daily, "SHORT", now=self.now)
        self.assertTrue(result["h1_confirmed"])
        self.assertTrue(result["trend_confirmed"])

    def test_opposite_direction_does_not_confirm(self):
        h1 = self.bars(80, interval=timedelta(hours=1), rising=True)
        daily = self.bars(80, interval=timedelta(days=1), rising=True)
        result = analyze_technical_confirmation(h1, daily, "SHORT", now=self.now)
        self.assertFalse(result["h1_confirmed"])
        self.assertFalse(result["trend_confirmed"])

    def test_unfinished_and_snapshot_bars_are_excluded(self):
        h1 = self.bars(80, interval=timedelta(hours=1), rising=True)
        h1.append({
            **h1[-1],
            "timestamp": self.now.isoformat(),
        })
        h1.append({
            **h1[-1],
            "timestamp": (self.now - timedelta(hours=1)).isoformat(),
            "is_data_snapshot": True,
        })
        daily = self.bars(80, interval=timedelta(days=1), rising=True)
        result = analyze_technical_confirmation(h1, daily, "LONG", now=self.now)
        self.assertEqual(result["h1_data_quality"]["unfinished_or_snapshot"], 2)
        self.assertTrue(result["h1_confirmed"])

    def test_insufficient_or_invalid_data_never_confirms(self):
        h1 = self.bars(20, interval=timedelta(hours=1), rising=True)
        daily = self.bars(20, interval=timedelta(days=1), rising=True)
        bad = {**self.bars(1, interval=timedelta(hours=1))[0],
               "high": {"value": "1"}, "low": {"value": "10"}}
        result = analyze_technical_confirmation(h1 + [bad], daily, "LONG", now=self.now)
        self.assertFalse(result["h1_confirmed"])
        self.assertFalse(result["trend_confirmed"])
        self.assertEqual(result["h1_data_quality"]["invalid_or_unparseable"], 1)


    def test_atr_targets_are_directional_and_use_closed_h1_bars(self):
        h1 = self.bars(80, interval=timedelta(hours=1), rising=True)
        long_result = calculate_atr_targets(h1, "LONG", 180.0, now=self.now)
        short_result = calculate_atr_targets(h1, "SHORT", 180.0, now=self.now)
        self.assertTrue(long_result["available"])
        self.assertTrue(short_result["available"])
        self.assertEqual(long_result["method"], "H1 ATR(14)")
        self.assertEqual(len(long_result["targets"]), 2)
        self.assertGreater(long_result["targets"][0], 180.0)
        self.assertGreater(long_result["targets"][1], long_result["targets"][0])
        self.assertLess(short_result["targets"][0], 180.0)
        self.assertLess(short_result["targets"][1], short_result["targets"][0])

    def test_atr_targets_fail_closed_without_enough_closed_bars(self):
        h1 = self.bars(10, interval=timedelta(hours=1), rising=True)
        result = calculate_atr_targets(h1, "LONG", 180.0, now=self.now)
        self.assertFalse(result["available"])
        self.assertEqual(result["reason"], "insufficient closed H1 history")


if __name__ == "__main__":
    unittest.main()
