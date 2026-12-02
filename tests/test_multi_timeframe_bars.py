import unittest
from scripts.multi_timeframe_bars import BarAggregationError, aggregate_daily_bars


def daily(day, opening, high, low, close, volume=10):
    return {"date": day, "open": opening, "high": high, "low": low, "close": close, "volume": volume}


class MultiTimeframeAggregationTests(unittest.TestCase):
    def test_weekly_ohlcv_aggregation(self):
        rows = [
            daily("2026-11-02", 10, 12, 9, 11),
            daily("2026-11-03", 11, 13, 10, 12),
            daily("2026-11-06", 12, 14, 11, 13),
            daily("2026-11-09", 13, 15, 12, 14),
        ]
        result = aggregate_daily_bars(rows, "weekly", as_of="2026-11-16")
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["period"], "2026-11-02")
        self.assertEqual(result[0]["open"], 10)
        self.assertEqual(result[0]["high"], 14)
        self.assertEqual(result[0]["low"], 9)
        self.assertEqual(result[0]["close"], 13)
        self.assertEqual(result[0]["volume"], 30)
        self.assertEqual(result[0]["observed_daily_sessions"], 3)

    def test_monthly_aggregation_and_calendar_boundary(self):
        rows = [
            daily("2026-01-30", 10, 11, 9, 10),
            daily("2026-02-02", 10, 13, 10, 12),
            daily("2026-02-27", 12, 14, 11, 13),
            daily("2026-03-02", 13, 15, 12, 14),
        ]
        result = aggregate_daily_bars(rows, "monthly", as_of="2026-04-01")
        self.assertEqual([x["period"] for x in result], ["2026-01", "2026-02", "2026-03"])
        self.assertEqual(result[1]["period_end"], "2026-02-28")
        self.assertEqual(result[1]["high"], 14)
        self.assertEqual(result[1]["close"], 13)

    def test_incomplete_current_week_is_excluded(self):
        rows = [
            daily("2026-11-30", 10, 11, 9, 10),
            daily("2026-12-01", 10, 12, 10, 11),
            daily("2026-12-02", 11, 13, 10, 12),
        ]
        result = aggregate_daily_bars(rows, "weekly", as_of="2026-12-02")
        self.assertEqual(len(result), 0)

    def test_incomplete_current_month_is_excluded(self):
        rows = [daily("2026-12-01", 10, 11, 9, 10), daily("2026-12-02", 10, 12, 10, 11)]
        self.assertEqual(aggregate_daily_bars(rows, "monthly", as_of="2026-12-02"), [])

    def test_sorting_is_deterministic(self):
        rows = [daily("2026-11-06", 12, 14, 11, 13), daily("2026-11-02", 10, 12, 9, 11)]
        result = aggregate_daily_bars(rows, "weekly", as_of="2026-11-16")
        self.assertEqual(result[0]["open"], 10)
        self.assertEqual(result[0]["close"], 13)

    def test_duplicate_dates_are_rejected(self):
        rows = [daily("2026-11-02", 10, 11, 9, 10), daily("2026-11-02", 10, 11, 9, 10)]
        with self.assertRaises(BarAggregationError):
            aggregate_daily_bars(rows, "weekly", as_of="2026-11-16")

    def test_invalid_ohlc_is_rejected(self):
        with self.assertRaises(BarAggregationError):
            aggregate_daily_bars([daily("2026-11-02", 10, 9, 11, 10)], "weekly", as_of="2026-11-16")

    def test_unsupported_timeframe_is_rejected(self):
        with self.assertRaises(BarAggregationError):
            aggregate_daily_bars([], "hourly", as_of="2026-11-16")


if __name__ == "__main__":
    unittest.main()
