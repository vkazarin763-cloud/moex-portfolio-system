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


if __name__ == "__main__":
    unittest.main()
