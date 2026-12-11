import io
import json
import urllib.error
import urllib.request
import unittest
from unittest.mock import MagicMock, patch

from signal_hub.telegram_delivery import _send_telegram_message


def _ok_response():
    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps({"ok": True}).encode()
    return response


class TelegramDeliveryRetryTests(unittest.TestCase):
    """Regression coverage for bounded retry behavior."""
    def test_retries_temporary_network_error_then_succeeds(self):
        request = urllib.request.Request("https://api.telegram.org/test")
        with patch("signal_hub.telegram_delivery.urllib.request.urlopen",
                   side_effect=[urllib.error.URLError("temporary"), _ok_response()]) as send, \
             patch("signal_hub.telegram_delivery.time.sleep") as sleep:
            sent, attempts, error = _send_telegram_message(request)
        self.assertTrue(sent)
        self.assertEqual(attempts, 2)
        self.assertIsNone(error)
        self.assertEqual(send.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_retries_server_error_then_succeeds(self):
        request = urllib.request.Request("https://api.telegram.org/test")
        server_error = urllib.error.HTTPError(
            request.full_url, 503, "unavailable", {}, io.BytesIO(b"")
        )
        with patch("signal_hub.telegram_delivery.urllib.request.urlopen",
                   side_effect=[server_error, _ok_response()]), \
             patch("signal_hub.telegram_delivery.time.sleep"):
            sent, attempts, error = _send_telegram_message(request)
        self.assertTrue(sent)
        self.assertEqual(attempts, 2)
        self.assertIsNone(error)

    def test_delivery_rewrites_final_report_with_direct_telegram_status(self):
        import tempfile
        from pathlib import Path
        from signal_hub.telegram_delivery import deliver
        report = {
            "delivery_enabled": False,
            "telegram_gateway": "not_configured",
            "agent_reviews": [{"instrument": "SBER@MISX", "direction": "LONG",
                               "status": "approved", "trade_plan": {}}],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "test-token",
                                           "TELEGRAM_CHAT_ID": "test-chat"}, clear=False):
                with patch("signal_hub.telegram_delivery._send_telegram_message",
                           return_value=(True, 1, None)):
                    deliver(path)
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(saved["delivery_enabled"])
        self.assertEqual(saved["delivery_method"], "direct_telegram_bot_api")
        self.assertEqual(saved["telegram_gateway"], "Telegram Bot API")
        self.assertTrue(saved["delivery_report_updated"])
        self.assertEqual(saved["telegram_sent"], 1)
        self.assertEqual(saved["agent_gateway_delivery_enabled"], False)

    def test_does_not_retry_permanent_client_error(self):
        request = urllib.request.Request("https://api.telegram.org/test")
        client_error = urllib.error.HTTPError(
            request.full_url, 400, "bad request", {}, io.BytesIO(b"")
        )
        with patch("signal_hub.telegram_delivery.urllib.request.urlopen",
                   side_effect=client_error) as send, \
             patch("signal_hub.telegram_delivery.time.sleep") as sleep:
            sent, attempts, error = _send_telegram_message(request)
        self.assertFalse(sent)
        self.assertEqual(attempts, 1)
        self.assertEqual(error, "telegram_http_400")
        send.assert_called_once()
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
