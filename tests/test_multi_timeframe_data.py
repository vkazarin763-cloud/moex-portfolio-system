import unittest
from unittest.mock import patch

from scripts import multi_timeframe_data as mtf


class MultiTimeframeDataTests(unittest.TestCase):
    def test_interval_codes_are_explicit(self):
        self.assertEqual(mtf.INTERVALS, {
            "hourly": 60, "daily": 24, "weekly": 7, "monthly": 31
        })

    def test_get_json_retries_transient_request_failure(self):
        response = type("Response", (), {
            "__enter__": lambda self: self,
            "__exit__": lambda self, *args: None,
            "read": lambda self: b'{"ok": true}',
        })()
        with patch.object(mtf.urllib.request, "urlopen", side_effect=[OSError("temporary disconnect"), response]) as request, \\
             patch.object(mtf.time, "sleep") as sleep:
            result = mtf.get_json("/test")
        self.assertEqual(result, {"ok": True})
        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_get_json_reports_failure_after_three_attempts(self):
        with patch.object(mtf.urllib.request, "urlopen", side_effect=OSError("offline")) as request, \\
             patch.object(mtf.time, "sleep") as sleep:
            with self.assertRaisesRegex(mtf.IssError, "after 3 attempts"):
                mtf.get_json("/test")
        self.assertEqual(request.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_table_rows_maps_columns(self):
        payload = {"candles": {"columns": ["begin", "close"], "data": [["2026-01-01", 10]]}}
        self.assertEqual(mtf.table_rows(payload, "candles"), [{"begin": "2026-01-01", "close": 10}])

    def test_table_rows_rejects_missing_table(self):
        with self.assertRaises(mtf.IssError):
            mtf.table_rows({}, "candles")

    def test_candle_bounds_uses_actual_iss_rows(self):
        item = {"engine": "stock", "market": "shares", "board": "TQBR", "symbol": "SBER"}
        payload = {"borders": {
            "columns": ["begin", "end", "interval"],
            "data": [["2026-01-01 10:00:00", "2026-03-01 18:00:00", 60], ["2007-07-01 00:00:00", "2026-12-31 00:00:00", 31]],
        }}
        with patch.object(mtf, "get_json", return_value=payload):
            result = mtf.candle_bounds(item, 60)
        self.assertTrue(result["available"])
        self.assertEqual(result["first_candle"], "2026-01-01 10:00:00")
        self.assertEqual(result["last_candle"], "2026-03-01 18:00:00")

    def test_candle_bounds_filters_requested_interval(self):
        item = {"engine": "stock", "market": "shares", "board": "TQBR", "symbol": "SBER"}
        payload = {"borders": {
            "columns": ["begin", "end", "interval"],
            "data": [
                ["2011-11-17 10:00:00", "2026-12-02 16:34:42", 60],
                ["2007-07-01 00:00:00", "2026-12-31 00:00:00", 31],
            ],
        }}
        with patch.object(mtf, "get_json", return_value=payload):
            result = mtf.candle_bounds(item, 60)
        self.assertEqual(result["first_candle"], "2011-11-17 10:00:00")
        self.assertEqual(result["last_candle"], "2026-12-02 16:34:42")
        self.assertEqual(result["reported_rows"], 1)

    def test_empty_candle_bounds_is_not_fabricated(self):
        item = {"engine": "stock", "market": "shares", "board": "TQBR", "symbol": "SBER"}
        payload = {"borders": {"columns": ["begin", "end", "interval"], "data": []}}
        with patch.object(mtf, "get_json", return_value=payload):
            result = mtf.candle_bounds(item, 60)
        self.assertFalse(result["available"])
        self.assertIsNone(result["first_candle"])

    def test_fetch_candles_counts_invalid_and_duplicates(self):
        item = {"engine": "stock", "market": "shares", "board": "TQBR", "symbol": "SBER"}
        rows = [
            ["2026-01-01 10:00:00", 10, 11, 9, 10.5, 100],
            ["2026-01-01 10:00:00", 10, 11, 9, 10.5, 100],
            ["2026-01-01 11:00:00", 10, 9, 11, 10.5, 100],
        ]
        payload = {"candles": {"columns": ["begin", "open", "high", "low", "close", "volume"], "data": rows}}
        with patch.object(mtf, "get_json", return_value=payload):
            result = mtf.fetch_candles(item, 60, "2026-01-01", "2026-01-02")
        self.assertEqual(result["raw_candle_count"], 3)
        self.assertEqual(result["valid_candle_count"], 2)
        self.assertEqual(result["invalid_ohlcv_rows"], 1)
        self.assertEqual(result["duplicate_timestamps"], 1)

    def test_fetch_candles_reports_page_cap_without_silent_truncation(self):
        item = {"engine": "stock", "market": "shares", "board": "TQBR", "symbol": "SBER"}
        rows = [["2026-01-01 10:00:00", 10, 11, 9, 10.5, 100]] * mtf.PAGE_SIZE
        payload = {"candles": {"columns": ["begin", "open", "high", "low", "close", "volume"], "data": rows}}
        with patch.object(mtf, "MAX_PAGES", 2), patch.object(mtf, "get_json", return_value=payload):
            result = mtf.fetch_candles(item, 60, "2026-01-01", "2026-01-02")
        self.assertEqual(result["page_count"], 2)
        self.assertTrue(result["page_limit_reached"])
        self.assertEqual(result["raw_candle_count"], 2 * mtf.PAGE_SIZE)

    def test_fetch_candles_marks_complete_when_last_page_is_short(self):
        item = {"engine": "stock", "market": "shares", "board": "TQBR", "symbol": "SBER"}
        rows = [["2026-01-01 10:00:00", 10, 11, 9, 10.5, 100]]
        payload = {"candles": {"columns": ["begin", "open", "high", "low", "close", "volume"], "data": rows}}
        with patch.object(mtf, "MAX_PAGES", 2), patch.object(mtf, "get_json", return_value=payload):
            result = mtf.fetch_candles(item, 60, "2026-01-01", "2026-01-02")
        self.assertFalse(result["page_limit_reached"])

    def test_non_finite_values_are_rejected(self):
        item = {"engine": "stock", "market": "shares", "board": "TQBR", "symbol": "SBER"}
        rows = [["2026-01-01 10:00:00", 10, float("inf"), 9, 10.5, 100]]
        payload = {"candles": {"columns": ["begin", "open", "high", "low", "close", "volume"], "data": rows}}
        with patch.object(mtf, "get_json", return_value=payload):
            result = mtf.fetch_candles(item, 60, "2026-01-01", "2026-01-02")
        self.assertEqual(result["valid_candle_count"], 0)
        self.assertEqual(result["invalid_ohlcv_rows"], 1)


    def test_hourly_daily_alignment_uses_actual_daily_sessions(self):
        hourly = [
            {"begin": "2026-01-05 10:00:00"},
            {"begin": "2026-01-05 11:00:00"},
            {"begin": "2026-01-07 10:00:00"},
        ]
        daily = [
            {"begin": "2026-01-05"},
            {"begin": "2026-01-06"},
            {"begin": "2026-01-07"},
        ]
        result = mtf._hourly_daily_alignment(hourly, daily)
        self.assertEqual(result["daily_sessions"], 3)
        self.assertEqual(result["hourly_observed_sessions"], 2)
        self.assertEqual(result["daily_sessions_without_hourly_candles"], ["2026-01-06"])
        self.assertEqual(result["daily_sessions_without_hourly_candle_count"], 1)
        self.assertEqual(result["hourly_candles_per_observed_date_min"], 1)
        self.assertEqual(result["hourly_candles_per_observed_date_max"], 2)


if __name__ == "__main__":
    unittest.main()
