import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from portfolio_engine.data.moex_iss import MoexQuote
from portfolio_engine.mark_to_market import mark_open_virtual_shorts


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


class FakeStore:
    def __init__(self, rows):
        self.rows = rows
        self.marks = []
    def fetch_open_trades(self):
        return self.rows
    def record_mark(self, **kwargs):
        self.marks.append(kwargs)
        return True


class MarkToMarketTests(unittest.TestCase):
    def row(self):
        return {"trade_id":"t1","instrument":"SBER","entry_price":"250",
                "quantity":10,"open_fee":"7"}

    def quote(self, *, observed=NOW-timedelta(seconds=10), last=D("240")):
        return MoexQuote("SBER","TQBR",last,D("239"),D("241"),None,observed)

    def test_records_net_short_pnl_after_opening_fee(self):
        store = FakeStore([self.row()])
        result = mark_open_virtual_shorts(store, {"SBER":self.quote()}, as_of=NOW)
        self.assertTrue(result[0].recorded)
        self.assertEqual(result[0].net_pnl, D("93"))
        self.assertEqual(store.marks[0]["gross_pnl"], D("100"))
        self.assertEqual(store.marks[0]["open_fee"], D("7"))

    def test_missing_quote_skips_trade(self):
        result = mark_open_virtual_shorts(FakeStore([self.row()]), {}, as_of=NOW)
        self.assertEqual(result[0].exclusion, "missing_quote")

    def test_stale_quote_skips_trade(self):
        old = self.quote(observed=NOW-timedelta(minutes=10))
        result = mark_open_virtual_shorts(FakeStore([self.row()]), {"SBER":old}, as_of=NOW)
        self.assertEqual(result[0].exclusion, "stale_or_future_quote")

    def test_future_quote_skips_trade(self):
        future = self.quote(observed=NOW+timedelta(seconds=1))
        result = mark_open_virtual_shorts(FakeStore([self.row()]), {"SBER":future}, as_of=NOW)
        self.assertEqual(result[0].exclusion, "stale_or_future_quote")

    def test_duplicate_mark_is_reported(self):
        class DuplicateStore(FakeStore):
            def record_mark(self, **kwargs):
                return False
        result = mark_open_virtual_shorts(DuplicateStore([self.row()]),
            {"SBER":self.quote()}, as_of=NOW)
        self.assertFalse(result[0].recorded)
        self.assertEqual(result[0].exclusion, "duplicate_mark")


if __name__ == "__main__":
    unittest.main()
