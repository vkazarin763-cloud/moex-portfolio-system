import io
import json
import urllib.error
import urllib.request
from unittest.mock import MagicMock, patch

from signal_hub.telegram_delivery import _send_telegram_message


def _ok_response():
    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps({"ok": True}).encode()
    return response


def test_retries_temporary_network_error_then_succeeds():
    request = urllib.request.Request("https://api.telegram.org/test")
    with patch("signal_hub.telegram_delivery.urllib.request.urlopen",
               side_effect=[urllib.error.URLError("temporary"), _ok_response()]) as send, \
         patch("signal_hub.telegram_delivery.time.sleep") as sleep:
        sent, attempts, error = _send_telegram_message(request)
    assert sent is True
    assert attempts == 2
    assert error is None
    assert send.call_count == 2
    sleep.assert_called_once_with(1)


def test_retries_server_error_then_succeeds():
    request = urllib.request.Request("https://api.telegram.org/test")
    server_error = urllib.error.HTTPError(
        request.full_url, 503, "unavailable", {}, io.BytesIO(b"")
    )
    with patch("signal_hub.telegram_delivery.urllib.request.urlopen",
               side_effect=[server_error, _ok_response()]), \
         patch("signal_hub.telegram_delivery.time.sleep"):
        sent, attempts, error = _send_telegram_message(request)
    assert sent is True
    assert attempts == 2
    assert error is None


def test_does_not_retry_permanent_client_error():
    request = urllib.request.Request("https://api.telegram.org/test")
    client_error = urllib.error.HTTPError(
        request.full_url, 400, "bad request", {}, io.BytesIO(b"")
    )
    with patch("signal_hub.telegram_delivery.urllib.request.urlopen",
               side_effect=client_error) as send, \
         patch("signal_hub.telegram_delivery.time.sleep") as sleep:
        sent, attempts, error = _send_telegram_message(request)
    assert sent is False
    assert attempts == 1
    assert error == "telegram_http_400"
    send.assert_called_once()
    sleep.assert_not_called()
