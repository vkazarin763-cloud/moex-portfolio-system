import unittest
from decimal import Decimal as D

from portfolio_engine.execution.finam_readonly import (
    FinamAPIError, FinamReadOnlyClient,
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
