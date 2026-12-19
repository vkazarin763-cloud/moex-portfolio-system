import unittest
from decimal import Decimal as D

from portfolio_engine.execution.finam_readonly import (
    FinamAPIError, FinamNewsPageLimitError, FinamReadOnlyClient,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
    def raise_for_status(self):
        pass
    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = []
    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return FakeResponse(self.payloads.pop(0))


class FinamReadOnlyTests(unittest.TestCase):
    def test_authentication_discovers_account_ids_and_readonly_flag(self):
        http = FakeSession([{"token": "jwt"}, {"account_ids": ["A1"], "readonly": False}])
        client = FinamReadOnlyClient("secret-value", session=http)
        session = client.authenticate()
        self.assertEqual(session.account_ids, ("A1",))
        self.assertFalse(session.readonly)
        self.assertEqual(http.calls[0][0:2], ("POST", "https://api.finam.ru/v1/sessions"))
        self.assertNotIn("secret-value", repr(session))

    def test_account_snapshot_normalizes_positions_and_cash(self):
        http = FakeSession([{"account_id": "A1", "type": "BROKER", "status": "ACTIVE",
            "equity": {"value": "12500.25"}, "unrealized_profit": {"value": "25.25"},
            "cash": [{"currency_code": "RUB", "units": 1000, "nanos": 500000000}],
            "positions": [{"symbol": "SBER@MISX", "quantity": {"value": "1"},
                "average_price": {"value": "250"}, "current_price": {"value": "275"}}]}])
        client = FinamReadOnlyClient("secret", session=http)
        client._access_token = "jwt"
        client._account_ids = ("A1",)
        account = client.get_account("A1")
        self.assertEqual(account.equity, D("12500.25"))
        self.assertEqual(account.cash, (("RUB", D("1000.5")),))
        self.assertEqual(account.positions[0].symbol, "SBER@MISX")
        self.assertEqual(account.positions[0].quantity, D("1"))


    def test_news_history_uses_publication_interval_and_cursor(self):
        http = FakeSession([{"items": [{"id": 7, "published_at": {"seconds": 1}}], "next_cursor": "next"}])
        client = FinamReadOnlyClient("secret", session=http)
        client._access_token = "jwt"
        from datetime import datetime, timezone
        result = client.get_news_history(
            datetime(2026, 12, 1, tzinfo=timezone.utc),
            datetime(2026, 12, 2, tzinfo=timezone.utc),
            symbols=("SBER@MISX",), page_size=20, cursor="prev",
        )
        self.assertEqual(result["next_cursor"], "next")
        self.assertEqual(http.calls[0][1], "https://api.finam.ru/v1/news/history")
        self.assertEqual(http.calls[0][2]["params"]["cursor"], "prev")
        self.assertEqual(http.calls[0][2]["params"]["time_range.from"], "2026-12-01T00:00:00Z")

    def test_paginated_news_history_normalizes_and_keeps_latest_version(self):
        from datetime import datetime, timezone
        item = {"id": 8, "version": 1, "source": "finam", "title": "Old",
                "text": "old text", "published_at": {"seconds": 1000, "nanos": 0},
                "received_at": {"seconds": 1001, "nanos": 0},
                "symbols": ["SBER@MISX"], "deleted": False}
        revised = dict(item, version=2, title="Updated")
        http = FakeSession([
            {"items": [item], "next_cursor": "page2"},
            {"items": [revised], "next_cursor": ""},
        ])
        client = FinamReadOnlyClient("secret", session=http)
        client._access_token = "jwt"
        events = client.get_all_news_history(
            datetime(2026, 12, 1, tzinfo=timezone.utc),
            datetime(2026, 12, 2, tzinfo=timezone.utc),
            symbols=("SBER@MISX",),
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].version, 2)
        self.assertEqual(events[0].title, "Updated")
        self.assertEqual(http.calls[1][2]["params"]["cursor"], "page2")

    def test_page_limit_exposes_partial_events_without_claiming_completeness(self):
        from datetime import datetime, timezone
        item = {"id": 9, "version": 1, "source": "finam", "title": "Latest",
                "text": "partial", "published_at": {"seconds": 1000, "nanos": 0},
                "symbols": [], "deleted": False}
        http = FakeSession([{"items": [item], "next_cursor": "more"}])
        client = FinamReadOnlyClient("secret", session=http)
        client._access_token = "jwt"
        with self.assertRaises(FinamNewsPageLimitError) as raised:
            client.get_all_news_history(
                datetime(2026, 12, 1, tzinfo=timezone.utc),
                datetime(2026, 12, 2, tzinfo=timezone.utc),
                max_pages=1,
            )
        self.assertEqual(len(raised.exception.events), 1)
        self.assertEqual(raised.exception.pages_fetched, 1)
        self.assertEqual(raised.exception.events[0].title, "Latest")

    def test_news_history_repeated_cursor_fails_closed(self):
        from datetime import datetime, timezone
        item = {"id": 8, "version": 1, "source": "finam", "title": "x", "text": "y",
                "published_at": {"seconds": 1000, "nanos": 0}, "symbols": [], "deleted": False}
        http = FakeSession([{"items": [item], "next_cursor": "same"},
                            {"items": [item], "next_cursor": "same"}])
        client = FinamReadOnlyClient("secret", session=http)
        client._access_token = "jwt"
        with self.assertRaises(FinamAPIError):
            client.get_all_news_history(
                datetime(2026, 12, 1, tzinfo=timezone.utc),
                datetime(2026, 12, 2, tzinfo=timezone.utc),
            )

    def test_news_history_rejects_naive_or_invalid_interval(self):
        from datetime import datetime, timezone
        client = FinamReadOnlyClient("secret", session=FakeSession([]))
        client._access_token = "jwt"
        with self.assertRaises(ValueError):
            client.get_news_history(datetime(2026, 12, 1), datetime(2026, 12, 2, tzinfo=timezone.utc))

    def test_account_read_requires_authentication(self):
        client = FinamReadOnlyClient("secret", session=FakeSession([]))
        with self.assertRaises(FinamAPIError):
            client.get_account("A1")

    def test_account_outside_token_allowlist_is_rejected_without_request(self):
        http = FakeSession([])
        client = FinamReadOnlyClient("secret", session=http)
        client._access_token = "jwt"
        client._account_ids = ("A2",)
        with self.assertRaises(FinamAPIError):
            client.get_account("A1")
        self.assertEqual(http.calls, [])

    def test_account_id_mismatch_fails_closed(self):
        http = FakeSession([{"account_id": "OTHER", "positions": [], "cash": []}])
        client = FinamReadOnlyClient("secret", session=http)
        client._access_token = "jwt"
        client._account_ids = ("A1",)
        with self.assertRaises(FinamAPIError):
            client.get_account("A1")


if __name__ == "__main__":
    unittest.main()
