import unittest
from datetime import datetime, timezone
from decimal import Decimal as D

from portfolio_engine.storage.supabase_short_trade_store import SupabaseShortTradeStore
from portfolio_engine.virtual_short_ledger import open_short


class FakeResponse:
    def __init__(self, status_code=201, rows=None, text="[]"):
        self.status_code = status_code
        self._rows = rows if rows is not None else []
        self.text = text
    def json(self):
        return self._rows


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []
    def post(self, url, *, json, headers, timeout):
        self.calls.append(("POST", url, json, headers, timeout))
        return self.response
    def get(self, url, *, headers, timeout):
        self.calls.append(("GET", url, None, headers, timeout))
        return self.response


class SupabaseShortTradeStoreTests(unittest.TestCase):
    def trade(self):
        return open_short(instrument="SBER", opened_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
                          entry_price=D("250"), lots=1, lot_size=10, thesis_id="abc123")

    def test_insert_returns_true_and_sends_unique_cycle_key(self):
        session = FakeSession(FakeResponse(rows=[{"trade_id": "id"}], text='[{"trade_id":"id"}]'))
        store = SupabaseShortTradeStore("https://example.supabase.co", "server-secret", session)
        self.assertTrue(store.save_if_new(self.trade(), evidence_keys=("N:finam:42:1",)))
        url, payload, headers, timeout = session.calls[0]
        self.assertIn("on_conflict=cycle_key", url)
        self.assertEqual(payload["cycle_key"], "abc123")
        self.assertEqual(payload["evidence_keys"], ["N:finam:42:1"])
        self.assertIn("resolution=ignore-duplicates", headers["Prefer"])
        self.assertEqual(headers["Authorization"], "Bearer server-secret")

    def test_conflict_returns_false_without_overwriting_existing_trade(self):
        session = FakeSession(FakeResponse(rows=[], text="[]"))
        store = SupabaseShortTradeStore("https://example.supabase.co", "server-secret", session)
        self.assertFalse(store.save_if_new(self.trade()))

    def test_missing_thesis_key_fails_closed(self):
        session = FakeSession(FakeResponse())
        store = SupabaseShortTradeStore("https://example.supabase.co", "server-secret", session)
        trade = open_short(instrument="SBER", opened_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
                           entry_price=D("250"), lots=1, lot_size=10)
        with self.assertRaises(ValueError):
            store.save_if_new(trade)

    def test_http_error_is_not_treated_as_duplicate(self):
        session = FakeSession(FakeResponse(status_code=401, text="unauthorized"))
        store = SupabaseShortTradeStore("https://example.supabase.co", "server-secret", session)
        with self.assertRaises(RuntimeError):
            store.save_if_new(self.trade())


if __name__ == "__main__":
    unittest.main()
