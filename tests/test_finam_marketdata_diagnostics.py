import unittest
from unittest.mock import Mock

from signal_hub.finam_marketdata import FinamMarketData


class FinamCatalogueDiagnosticsTests(unittest.TestCase):
    def test_catalogue_load_records_page_request_and_parse_timings(self):
        session = Mock()
        response = Mock()
        response.json.return_value = {
            "assets": [
                {"symbol": "SBER@MISX", "ticker": "SBER", "mic": "MISX", "type": "stock"}
            ],
            "next_cursor": None,
        }
        response.headers = {"Content-Length": "128"}
        response.elapsed.total_seconds.return_value = 0.12
        session.get.return_value = response

        client = FinamMarketData(secret="test-secret", session=session)
        client.token = "test-token"
        client._load_assets()

        diagnostics = client._assets_load_diagnostics
        self.assertEqual(diagnostics["pages"], 1)
        self.assertEqual(diagnostics["assets_returned"], 1)
        self.assertEqual(len(diagnostics["pages_detail"]), 1)
        page = diagnostics["pages_detail"][0]
        self.assertEqual(page["page"], 1)
        self.assertEqual(page["response_elapsed_seconds"], 0.12)
        self.assertEqual(page["assets_returned"], 1)
        self.assertEqual(page["content_length_bytes"], 128)
        self.assertFalse(page["has_next_cursor"])
        self.assertGreaterEqual(page["request_seconds"], 0)
        self.assertGreaterEqual(page["json_parse_seconds"], 0)
        self.assertGreaterEqual(diagnostics["total_elapsed_seconds"], 0)
        self.assertEqual(client.resolve_symbol("SBER"), "SBER@MISX")


if __name__ == "__main__":
    unittest.main()
