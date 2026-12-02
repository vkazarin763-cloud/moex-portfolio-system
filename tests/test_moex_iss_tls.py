import os
import ssl
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.moex_iss_tls import create_iss_ssl_context


class MoexIssTlsTests(unittest.TestCase):
    def test_default_context_keeps_standard_trust_store(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch("scripts.moex_iss_tls.ssl.create_default_context", return_value="default") as factory:
                self.assertEqual(create_iss_ssl_context(), "default")
                factory.assert_called_once_with()

    def test_explicit_ca_bundle_is_used_with_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "bundle.pem"
            bundle.write_text("test", encoding="utf-8")
            with patch.dict(os.environ, {"MOEX_CA_BUNDLE": str(bundle)}):
                with patch("scripts.moex_iss_tls.ssl.create_default_context", return_value="verified") as factory:
                    self.assertEqual(create_iss_ssl_context(), "verified")
                    factory.assert_called_once_with(cafile=str(bundle))

    def test_missing_ca_bundle_fails_closed(self):
        with patch.dict(os.environ, {"MOEX_CA_BUNDLE": "/no/such/moex-ca.pem"}):
            with self.assertRaises(FileNotFoundError):
                create_iss_ssl_context()


if __name__ == "__main__":
    unittest.main()
