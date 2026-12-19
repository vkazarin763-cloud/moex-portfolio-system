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
        method, url, payload, headers, timeout = session.calls[0]
        self.assertEqual(method, "POST")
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

    def test_fetch_open_trades_uses_server_role_and_open_filter(self):
        rows = [{"trade_id":"id","instrument":"SBER","entry_price":"250","quantity":10,"open_fee":"7"}]
        session = FakeSession(FakeResponse(rows=rows, text='[{"trade_id":"id"}]'))
        store = SupabaseShortTradeStore("https://example.supabase.co", "server-secret", session)
        self.assertEqual(store.fetch_open_trades(), rows)
        method, url, _, headers, _ = session.calls[0]
        self.assertEqual(method, "GET")
        self.assertIn("state=eq.OPEN", url)
        self.assertEqual(headers["Authorization"], "Bearer server-secret")

    def test_record_mark_is_idempotent(self):
        session = FakeSession(FakeResponse(rows=[{"id":"mark"}], text='[{"id":"mark"}]'))
        store = SupabaseShortTradeStore("https://example.supabase.co", "server-secret", session)
        inserted = store.record_mark(trade_id="t1", instrument="SBER",
            observed_at=datetime(2026,12,18,tzinfo=timezone.utc), mark_price=D("240"),
            quantity=10, gross_pnl=D("100"), open_fee=D("7"),
            estimated_close_fee=D("0"), net_pnl=D("93"), source="MOEX_ISS")
        self.assertTrue(inserted)
        method, url, payload, headers, _ = session.calls[0]
        self.assertEqual(method, "POST")
        self.assertIn("on_conflict=trade_id,observed_at", url)
        self.assertEqual(payload["net_pnl"], "93")
        self.assertIn("resolution=ignore-duplicates", headers["Prefer"])

    def test_duplicate_mark_returns_false(self):
        session = FakeSession(FakeResponse(rows=[], text="[]"))
        store = SupabaseShortTradeStore("https://example.supabase.co", "server-secret", session)
        inserted = store.record_mark(trade_id="t1", instrument="SBER",
            observed_at=datetime(2026,12,18,tzinfo=timezone.utc), mark_price=D("240"),
            quantity=10, gross_pnl=D("100"), open_fee=D("7"),
            estimated_close_fee=D("0"), net_pnl=D("93"), source="MOEX_ISS")
        self.assertFalse(inserted)

    def test_http_error_is_not_treated_as_duplicate(self):
        session = FakeSession(FakeResponse(status_code=401, text="unauthorized"))
        store = SupabaseShortTradeStore("https://example.supabase.co", "server-secret", session)
        with self.assertRaises(RuntimeError):
            store.save_if_new(self.trade())


if __name__ == "__main__":
    unittest.main()
