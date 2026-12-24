import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from portfolio_engine.paper.news_window import collect, Coverage
from portfolio_engine.paper import news
from portfolio_engine.execution.finam_readonly import FinamAPIError


NOW = datetime(2026, 12, 24, 19, tzinfo=timezone.utc)
START = NOW - timedelta(days=3)


class FakeClient:
    def __init__(self, mode="normal"):
        self.calls = []
        self.mode = mode

    def get_news_history(self, start, end, *, page_size, cursor):
        self.calls.append((start, end, cursor, page_size))
        if self.mode == "error":
            raise FinamAPIError("sanitized")
        if self.mode == "repeat":
            return {"items": [], "next_cursor": "constant"}
        if self.mode == "malformed":
            return {"items": [{"id": 1}]}
        n = {"": 0, "a": 1, "b": 2}[cursor]
        # Same ID appears throughout the interval, including a deletion.
        item = {"id": 7, "version": n+1, "source": "finam",
                "published_at": end.isoformat(), "title": "test", "deleted": n == 2}
        return {"items": [item], "next_cursor": ("a", "b", "")[n]}


class NewsWindowTests(unittest.TestCase):
    def test_complete_even_above_old_page_cap(self):
        c = FakeClient()
        result = collect(c, START, NOW)
        self.assertTrue(result.complete)
        self.assertEqual((result.pages, result.windows, result.total_windows), (18, 6, 6))
        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.events[0].version, 3)
        self.assertTrue(result.events[0].deleted)
        self.assertEqual(c.calls[0][1], NOW)
        self.assertEqual(c.calls[-1][0], START)
        # Each cursor sequence restarts for each window and overlaps boundaries.
        for i in range(0, 15, 3):
            self.assertEqual(c.calls[i][2], "")
            self.assertGreaterEqual(c.calls[i+3][1], c.calls[i][0])

    def test_global_page_budget_fails_closed(self):
        c = FakeClient()
        result = collect(c, START, NOW, max_pages=5)
        self.assertFalse(result.complete)
        self.assertEqual(result.reason, "page_budget")
        self.assertEqual(len(c.calls), 5)
        self.assertEqual(result.windows, 1)

    def test_repeated_cursor(self):
        result = collect(FakeClient("repeat"), START, NOW)
        self.assertFalse(result.complete)
        self.assertEqual(result.reason, "repeated_cursor")
        self.assertEqual(result.pages, 2)

    def test_transport_error(self):
        result = collect(FakeClient("error"), START, NOW)
        self.assertFalse(result.complete)
        self.assertEqual(result.reason, "provider_or_data_error")

    def test_malformed_page(self):
        result = collect(FakeClient("malformed"), START, NOW)
        self.assertFalse(result.complete)
        self.assertEqual(result.reason, "provider_or_data_error")

    @patch("portfolio_engine.paper.news_window.monotonic", side_effect=[0, 181])
    def test_time_budget(self, _):
        result = collect(FakeClient(), START, NOW)
        self.assertFalse(result.complete)
        self.assertEqual(result.reason, "time_budget")
        self.assertEqual(result.pages, 0)

    @patch("portfolio_engine.paper.news.review")
    @patch("portfolio_engine.paper.news.collect", return_value=Coverage((), False, 60, 2, 6, "page_budget"))
    @patch("portfolio_engine.paper.news.checkpoint", return_value={"identity": {"instruments": [{"secid":"SBER"}]}})
    @patch("portfolio_engine.paper.news.FinamReadOnlyClient.from_env")
    def test_incomplete_preserves_veto_without_ai(self, _, __, ___, review):
        result = news.refresh({"watch":["SBER"], "reviews":{"old":{"tickers":["SBER"]}}})
        self.assertFalse(result["complete"])
        self.assertEqual(result["watch"], ["SBER"])
        self.assertIn("old", result["reviews"])
        self.assertEqual(result["coverage"]["reason"], "page_budget")
        review.assert_not_called()


if __name__ == "__main__":
    unittest.main()
