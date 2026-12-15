import unittest

import requests

from research.carver_moex.history_audit import audit_candles, fetch_daily_candles


class Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


class Session:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        return Response(self.pages[len(self.calls) - 1])


class HistoryAuditTests(unittest.TestCase):
    def test_paginates_until_short_page_and_preserves_ticker(self):
        pages = [
            {"candles": {"columns": ["begin", "open"], "data": [["2026-01-01", 1], ["2026-01-02", 2]]}},
            {"candles": {"columns": ["begin", "open"], "data": [["2026-01-05", 3]]}},
        ]
        session = Session(pages)
        rows = fetch_daily_candles(
            "SiZ6", "2026-01-01", "2026-01-31",
            session=session, page_size=2,
        )
        self.assertEqual(len(rows), 3)
        self.assertEqual(session.calls[0][0].endswith("/SiZ6/candles.json"), True)
        self.assertEqual(session.calls[1][1]["start"], 2)

    def test_audits_duplicates_zero_volume_and_invalid_ohlc(self):
        rows = [
            {"begin": "2026-01-01", "open": 10, "close": 11, "high": 12, "low": 9, "volume": 100},
            {"begin": "2026-01-01", "open": 10, "close": 11, "high": 8, "low": 9, "volume": 0},
            {"begin": "2026-01-10", "open": 10, "close": 11, "high": 12, "low": 9, "volume": 100},
        ]
        result = audit_candles("SiZ6", rows)
        self.assertEqual(result["rows_received"], 3)
        self.assertEqual(result["duplicate_dates"], ["2026-01-01"])
        self.assertEqual(result["zero_volume_rows"], 1)
        self.assertEqual(result["invalid_ohlc_rows"], 1)
        self.assertEqual(len(result["long_calendar_gaps_for_review"]), 1)

    def test_retries_transient_timeout_without_disabling_tls(self):
        class FlakySession:
            def __init__(self):
                self.calls = 0

            def get(self, url, params=None, timeout=None):
                self.calls += 1
                if self.calls == 1:
                    raise requests.Timeout("temporary timeout")
                return Response({"candles": {"columns": ["begin", "open"], "data": [["2026-01-01", 1]]}})

        session = FlakySession()
        delays = []
        rows = fetch_daily_candles(
            "SiH6", "2026-01-01", "2026-01-31",
            session=session, page_size=2, sleep=delays.append,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(session.calls, 2)
        self.assertEqual(delays, [2.0])

    def test_rejects_reversed_date_range(self):
        with self.assertRaises(ValueError):
            fetch_daily_candles("SiZ6", "2026-02-01", "2026-01-01", session=Session([]))


if __name__ == "__main__":
    unittest.main()
