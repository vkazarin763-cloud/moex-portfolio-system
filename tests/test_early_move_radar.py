import unittest
from datetime import datetime, timedelta, timezone

from signal_hub.early_move_radar import analyze_early_move


class EarlyMoveRadarTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)

    def bars(self):
        result = []
        start = self.now - timedelta(hours=31)
        for index in range(30):
            stamp = start + timedelta(hours=index)
            # Broad prior range followed by six compressed candles near its top.
            if index < 23:
                low, high, close = 99.0, 101.0, 100.0
                volume = 1000
            else:
                low, high, close = 100.35, 100.55, 100.45
                volume = 3000 if index >= 26 else 1000
            result.append({
                "timestamp": stamp.isoformat(),
                "open": close,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
                "is_data_snapshot": False,
            })
        return result

    def quote(self, price=100.8):
        return {
            "price": price,
            "observed_at": (self.now - timedelta(seconds=30)).isoformat(),
        }

    def test_detects_ready_long_near_compressed_range_edge(self):
        result = analyze_early_move(self.bars(), self.quote(), now=self.now)
        self.assertEqual(result["status"], "detected")
        self.assertEqual(result["stage"], "READY")
        self.assertEqual(result["direction"], "LONG")
        self.assertTrue(result["evidence"]["range_compressed"])
        self.assertTrue(result["evidence"]["volume_expansion"])

    def test_confirms_trigger_only_after_closed_h1_breakout(self):
        bars = self.bars()
        last = bars[-1]
        last["open"] = 101.2
        last["close"] = 102.0
        last["high"] = 102.2
        last["low"] = 101.1
        result = analyze_early_move(bars, self.quote(102.1), now=self.now)
        self.assertEqual(result["stage"], "TRIGGER")
        self.assertEqual(result["direction"], "LONG")
        self.assertTrue(result["evidence"]["closed_h1_breakout"])

    def test_rejects_stale_quote(self):
        quote = self.quote()
        quote["observed_at"] = (self.now - timedelta(minutes=20)).isoformat()
        result = analyze_early_move(self.bars(), quote, now=self.now)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["reason"], "stale_or_future_quote")

    def test_rejects_insufficient_closed_h1_history(self):
        result = analyze_early_move(self.bars()[:20], self.quote(), now=self.now)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["reason"], "need_25_closed_valid_h1_bars")

    def test_does_not_confirm_unclosed_snapshot_bar(self):
        bars = self.bars()
        bars[-1]["is_data_snapshot"] = True
        result = analyze_early_move(bars, self.quote(), now=self.now)
        self.assertNotEqual(result.get("stage"), "TRIGGER")


if __name__ == "__main__":
    unittest.main()
