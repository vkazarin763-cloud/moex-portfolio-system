import hashlib
import os
import tempfile
import unittest
from unittest.mock import patch

import requests

from signal_hub.finam_marketdata import FinamMarketData
from signal_hub.moex_volatility import _install_moex_root_ca


class FakeResponse:
    def __init__(self, content=b"", payload=None, error=None):
        self.content = content
        self.payload = payload or {"asset": {"symbol": "ZF@XCBT"}}
        self.error = error
        self.text = "invalid symbol"

    def raise_for_status(self):
        if self.error:
            raise self.error

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []
        self.verify = True
        self.post_calls = []

    def post(self, url, **kwargs):
        self.post_calls.append((url, kwargs))
        return self.response

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


class FinamAssetDetailsTests(unittest.TestCase):
    def make_client(self, response):
        client = FinamMarketData.__new__(FinamMarketData)
        client.secret = "not-a-real-secret"
        client.token = "test-token"
        client.account_id = "account-123"
        client.session = FakeSession(response)
        client._assets_by_ticker = {"ZF@XCBT": "ZF@XCBT"}
        client._assets_metadata = []
        return client

    def test_asset_details_percent_encodes_symbol_as_one_path_segment(self):
        client = self.make_client(FakeResponse())
        result = client.asset_details("ZF@XCBT")
        self.assertIn("ZF%40XCBT", client.session.calls[0][0])
        self.assertEqual(client.session.calls[0][1]["params"], {"account_id": "account-123"})
        self.assertEqual(result["asset"]["symbol"], "ZF@XCBT")

    def test_asset_details_resolves_account_id_from_session_details(self):
        client = self.make_client(FakeResponse(payload={"asset": {"symbol": "ZF@XCBT"}}))
        client.account_id = None
        client.session.response = FakeResponse(payload={"account_ids": ["account-456"]})
        # Session details is fetched first; the following GET uses its account id.
        client.session.post = lambda url, **kwargs: FakeResponse(payload={"account_ids": ["account-456"]})
        result = client.asset_details("ZF@XCBT")
        self.assertEqual(client.account_id, "account-456")
        self.assertEqual(client.session.calls[0][1]["params"], {"account_id": "account-456"})
        self.assertEqual(result["asset"]["symbol"], "ZF@XCBT")

    def test_asset_details_preserves_finam_400_response_body(self):
        response = FakeResponse(error=requests.HTTPError("400 Client Error"))
        client = self.make_client(response)
        with self.assertRaisesRegex(requests.HTTPError, "invalid symbol"):
            client.asset_details("ZF@XCBT")


class MoexTlsTests(unittest.TestCase):
    def test_official_root_ca_is_pinned_and_added_without_disabling_tls(self):
        certificate = b"test-der-certificate"
        expected = hashlib.sha256(certificate).hexdigest()
        fake_response = FakeResponse(content=certificate)
        session = FakeSession(FakeResponse())
        with patch("signal_hub.moex_volatility.requests.get", return_value=fake_response), \
             patch("signal_hub.moex_volatility.MOEX_ROOT_CA_SHA256", expected):
            path = _install_moex_root_ca(session)
        try:
            self.assertTrue(os.path.exists(path))
            self.assertTrue(session.verify)
            with open(path, "rb") as bundle:
                self.assertIn(b"-----BEGIN CERTIFICATE-----", bundle.read())
        finally:
            os.unlink(path)

    def test_wrong_root_ca_fingerprint_is_rejected(self):
        fake_response = FakeResponse(content=b"untrusted-certificate")
        with patch("signal_hub.moex_volatility.requests.get", return_value=fake_response):
            with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
                _install_moex_root_ca(FakeSession(FakeResponse()))


if __name__ == "__main__":
    unittest.main()
