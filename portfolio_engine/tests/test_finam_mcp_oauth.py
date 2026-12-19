import unittest
from urllib.parse import parse_qs,urlsplit
from portfolio_engine.data.finam_mcp_probe import make_authorization_request,trusted_url

class FinamOAuthTests(unittest.TestCase):
    def test_pkce_request(self):
        url=make_authorization_request("https://ai.finam.ru/authorize","test-client",
            "http://127.0.0.1:8765/callback","a"*64,"test-state")
        params=parse_qs(urlsplit(url).query)
        self.assertEqual(params["state"],["test-state"])
        self.assertEqual(params["code_challenge_method"],["S256"])
        self.assertEqual(len(params["code_challenge"][0]),43)
        self.assertEqual(params["resource"],["https://ai.finam.ru/mcp"])
        self.assertNotIn("client_secret",params)
    def test_reject_foreign_host(self):
        for url in ("https://finam.ru.example.com/token","http://ai.finam.ru/token",
                    "https://user@ai.finam.ru/token"):
            with self.assertRaises(ValueError):
                trusted_url(url)
