import io
import json
import urllib.error
import urllib.request
import unittest
from unittest.mock import MagicMock, patch

from signal_hub.telegram_delivery import _copy_ticker, _format_signal, _send_telegram_message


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
                                           "TELEGRAM_CHAT_ID": "test-chat",
                                           "GITHUB_TOKEN": "test-github-token",
                                           "GITHUB_REPOSITORY": "owner/repo"}, clear=False), \
                 patch("signal_hub.telegram_delivery._load_delivery_state",
                       return_value=({"schema_version": 1, "sent": {}}, None)), \
                 patch("signal_hub.telegram_delivery._save_delivery_state",
                       return_value="saved-sha"), \
                 patch("signal_hub.telegram_delivery._send_telegram_message",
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


    def test_agent_signal_ends_at_ai_confidence_and_omits_diagnostics(self):
        message = _format_signal({
            "instrument": "RUAL@MISX",
            "direction": "SHORT",
            "quality_score": 99,
            "consensus": 7,
            "ai_confidence": 85,
            "quality_score_components": {"technical_h1": 12.5},
            "trade_plan": {
                "entry": 20.285, "stop": 20.50235714,
                "targets": [19.97, 19.74160714, 19.57858929],
            },
        }, "https://example.test/run")
        self.assertIn("Уверенность AI: 85/100", message)
        self.assertNotIn("Состав оценки", message)
        self.assertNotIn("Проверка и отчёт", message)
        self.assertNotIn("Реальные заявки", message)
        self.assertTrue(message.endswith("Уверенность AI: 85/100"))

    def test_copy_ticker_extracts_finam_symbol_without_mic(self):
        self.assertEqual(_copy_ticker("RUAL@MISX"), "RUAL")
        self.assertIsNone(_copy_ticker("RUAL"))
        self.assertIsNone(_copy_ticker("@MISX"))

    def test_delivery_adds_native_copy_text_button_for_instrument(self):
        import tempfile
        from pathlib import Path
        from signal_hub.telegram_delivery import deliver
        report = {
            "agent_reviews": [{
                "instrument": "RUAL@MISX", "direction": "SHORT",
                "status": "approved",
                "trade_plan": {"entry": 20.285, "stop": 20.5, "targets": [19.9, 19.7, 19.5]},
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "test-token",
                                           "TELEGRAM_CHAT_ID": "test-chat",
                                           "GITHUB_TOKEN": "test-github-token",
                                           "GITHUB_REPOSITORY": "owner/repo"}, clear=False), \
                 patch("signal_hub.telegram_delivery._load_delivery_state",
                       return_value=({"schema_version": 1, "sent": {}}, None)), \
                 patch("signal_hub.telegram_delivery._save_delivery_state",
                       return_value="saved-sha"), \
                 patch("signal_hub.telegram_delivery._send_telegram_message",
                       return_value=(True, 1, None)) as send:
                deliver(path)
            request = send.call_args.args[0]
            payload = json.loads(request.data.decode("utf-8"))
        button = payload["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(button["text"], "📋 RUAL")
        self.assertEqual(button["copy_text"]["text"], "RUAL")

    def test_delivery_identity_ignores_small_trade_plan_price_changes(self):
        from signal_hub.telegram_delivery import _delivery_identity
        first = {
            "instrument": "SBER@MISX", "direction": "SHORT",
            "trade_plan": {"entry": 300, "stop": 305, "targets": [295, 290, 285]},
        }
        refreshed = {
            "instrument": "SBER@MISX", "direction": "SHORT",
            "trade_plan": {"entry": 301, "stop": 306, "targets": [296, 291, 286]},
        }
        self.assertEqual(_delivery_identity(first), _delivery_identity(refreshed))

    def test_identical_trade_plan_is_not_sent_twice_to_same_chat(self):
        import tempfile
        from pathlib import Path
        from signal_hub.telegram_delivery import deliver, _delivery_identity
        review = {
            "instrument": "SBER@MISX", "direction": "SHORT", "status": "approved",
            "trade_plan": {"entry": 300, "stop": 305, "targets": [295, 290, 285]},
        }
        identity = _delivery_identity(review)
        state = {"schema_version": 1, "sent": {identity: {"chat_ids": ["test-chat"]}}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text(json.dumps({"agent_reviews": [review]}), encoding="utf-8")
            with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "test-token",
                                           "TELEGRAM_CHAT_ID": "test-chat",
                                           "GITHUB_TOKEN": "test-github-token",
                                           "GITHUB_REPOSITORY": "owner/repo"}, clear=False), \
                 patch("signal_hub.telegram_delivery._load_delivery_state",
                       return_value=(state, "existing-sha")), \
                 patch("signal_hub.telegram_delivery._send_telegram_message") as send:
                deliver(path)
            saved = json.loads(path.read_text(encoding="utf-8"))
        send.assert_not_called()
        self.assertEqual(saved["telegram_duplicates"], 1)
        self.assertEqual(saved["telegram_sent"], 0)

if __name__ == "__main__":
    unittest.main()
