import requests
import pytest

from research.carver_moex.history_audit import fetch_daily_candles


class FakeResponse:
    def __init__(self, payload=None):
        self.payload = payload or {"candles": {"columns": ["begin", "open", "close", "high", "low", "volume"], "data": []}}
        self.headers = {}

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FlakySession:
    def __init__(self, failures, response=None):
        self.failures = list(failures)
        self.response = response or FakeResponse()
        self.calls = 0

    def get(self, *args, **kwargs):
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return self.response


def test_retries_transient_connect_timeout_then_succeeds():
    session = FlakySession([requests.ConnectTimeout("temporary connect timeout")])
    delays = []
    rows = fetch_daily_candles(
        "SiZ4", "2024-12-01", "2024-12-31",
        session=session, sleep=delays.append,
    )
    assert rows == []
    assert session.calls == 2
    assert delays == [3.0]


def test_retry_delay_is_capped():
    session = FlakySession([
        requests.ReadTimeout("one"),
        requests.ReadTimeout("two"),
        requests.ReadTimeout("three"),
    ])
    delays = []
    fetch_daily_candles(
        "SiZ4", "2024-12-01", "2024-12-31",
        session=session, max_retries=4, retry_backoff_seconds=20,
        max_retry_delay_seconds=30, sleep=delays.append,
    )
    assert delays == [20, 30, 30]


def test_non_transient_http_error_is_not_retried():
    response = requests.Response()
    response.status_code = 404
    error = requests.HTTPError("not found", response=response)
    session = FlakySession([error])
    delays = []
    with pytest.raises(requests.HTTPError):
        fetch_daily_candles(
            "SiZ4", "2024-12-01", "2024-12-31",
            session=session, sleep=delays.append,
        )
    assert session.calls == 1
    assert delays == []
