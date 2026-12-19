import unittest
from decimal import Decimal as D

from portfolio_engine.data.moex_iss import MoexISSClient, MoexISSError


class FakeResponse:
    def __init__(self, payload): self.payload = payload
    def raise_for_status(self): pass
    def json(self): return self.payload


class FakeSession:
    def __init__(self, payloads): self.payloads, self.calls = list(payloads), []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.payloads.pop(0))


class MoexISSTests(unittest.TestCase):
    def test_share_search_preserves_listing_and_lot_metadata(self):
        http = FakeSession([{"securities": {
            "columns": ["secid", "shortname", "isin", "regnumber", "emitent_id",
                        "primary_boardid", "market", "engine", "lotsize", "currencyid", "listlevel"],
            "data": [["SBER", "Сбербанк", "RU0009029540", "1-03-01481-A", 123,
                      "TQBR", "shares", "stock", 10, "SUR", 1]]
        }}])
        shares = MoexISSClient(session=http).search_shares("Сбер", limit=10)
        self.assertEqual(shares[0].secid, "SBER")
        self.assertEqual(shares[0].lot_size, 10)
        self.assertEqual(shares[0].listing_level, 1)
        self.assertEqual(http.calls[0][1]["params"]["iss.only"], "securities")
        self.assertNotIn("iss.json", http.calls[0][1]["params"])

    def test_quote_returns_decimal_values(self):
        http = FakeSession([{"marketdata": {
            "columns": ["SECID", "LAST", "BID", "OFFER", "SYSTIME"],
            "data": [["SBER", "250.10", "250.00", "250.20", "2026-12-18 17:00:00"]]
        }}])
        quote = MoexISSClient(session=http).get_share_quote("SBER", "TQBR")
        self.assertEqual(quote.last, D("250.10"))
        self.assertEqual(quote.bid, D("250.00"))
        self.assertEqual(quote.spread_pct.quantize(D("0.000001")), D("0.079968"))
        self.assertIsNotNone(quote.observed_at)
        self.assertEqual(quote.observed_at.utcoffset().total_seconds(), 0)

    def test_malformed_column_rows_fail_closed(self):
        http = FakeSession([{"securities": {"columns": ["secid"], "data": [["SBER", "EXTRA"]]}}])
        with self.assertRaises(MoexISSError):
            MoexISSClient(session=http).search_shares()

    def test_invalid_limit_rejected_before_network(self):
        http = FakeSession([])
        with self.assertRaises(ValueError):
            MoexISSClient(session=http).search_shares(limit=0)
        self.assertEqual(http.calls, [])



    def test_daily_candles_parse_decimal_values_and_paginate(self):
        columns = ["begin", "end", "open", "high", "low", "close", "volume", "value"]
        first = ["2026-12-17 10:00:00", "2026-12-17 18:50:00",
                 "100", "110", "95", "105", "1000", "105000"]
        second = ["2026-12-18 10:00:00", "2026-12-18 18:50:00",
                  "105", "112", "103", "110", "1200", "132000"]
        http = FakeSession([
            {"candles": {"columns": columns, "data": [first]}},
            {"candles": {"columns": columns, "data": [second]}},
            {"candles": {"columns": columns, "data": []}},
        ])
        candles = MoexISSClient(session=http).get_daily_candles(
            "SBER", date_from="2026-12-17", date_till="2026-12-18", limit=1)
        self.assertEqual(len(candles), 2)
        self.assertEqual(candles[0].close, D("105"))
        self.assertEqual(candles[1].volume, D("1200"))
        self.assertEqual(http.calls[0][1]["params"]["interval"], 24)
        self.assertEqual(http.calls[1][1]["params"]["start"], 1)

    def test_daily_candles_reject_invalid_ohlc(self):
        columns = ["begin", "end", "open", "high", "low", "close", "volume", "value"]
        bad = ["2026-12-18 10:00:00", "2026-12-18 18:50:00",
               "100", "90", "95", "105", "1000", "105000"]
        http = FakeSession([{"candles": {"columns": columns, "data": [bad]}}])
        with self.assertRaises(MoexISSError):
            MoexISSClient(session=http).get_daily_candles(
                "SBER", date_from="2026-12-18", date_till="2026-12-18")

    def test_daily_candles_validate_date_range_before_network(self):
        http = FakeSession([])
        with self.assertRaises(ValueError):
            MoexISSClient(session=http).get_daily_candles(
                "SBER", date_from="2026-12-19", date_till="2026-12-18")
        self.assertEqual(http.calls, [])

if __name__ == "__main__":
    unittest.main()
