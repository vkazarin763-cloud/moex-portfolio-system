import os
import unittest
from unittest.mock import patch

import requests

from signal_hub.market_hours import MoexTradingCalendar


class FakeResponse:
    def raise_for_status(self):
        pass

    def json(self):
        return {
            "timetable": {
                "columns": ["week_day", "is_work_day", "start_time", "stop_time"],
                "data": [[1, 1, "07:00:00", "23:00:00"]],
            },
            "dailytable": {"columns": ["date", "is_work_day"], "data": []},
        }


class MarketHoursCaTests(unittest.TestCase):
    def test_calendar_uses_combined_moex_ca_bundle(self):
        class Session:
            headers = {}

            def __init__(self):
                self.calls = []

            def get(self, url, params, timeout, verify=True):
                self.calls.append({"url": url, "verify": verify})
                return FakeResponse()

        session = Session()
        with patch.dict(os.environ, {
            "MOEX_CA_BUNDLE": "/tmp/moex-combined.pem",
            "REQUESTS_CA_BUNDLE": "/etc/ssl/certs/ca-certificates.crt",
        }):
            calendar = MoexTradingCalendar(session=session)
            calendar._load_year("stock", 2026)

        self.assertEqual(len(session.calls), 1)
        self.assertEqual(session.calls[0]["verify"], "/tmp/moex-combined.pem")

    def test_calendar_retries_transient_connection_failure(self):
        class FlakySession:
            headers = {}

            def __init__(self):
                self.attempts = 0

            def get(self, url, params, timeout, verify=True):
                self.attempts += 1
                if self.attempts == 1:
                    raise requests.exceptions.ConnectionError("temporary TLS reset")
                return FakeResponse()

        session = FlakySession()
        with patch("signal_hub.market_hours.time_module.sleep"):
            calendar = MoexTradingCalendar(session=session)
            calendar._load_year("futures", 2026)

        self.assertEqual(session.attempts, 2)


if __name__ == "__main__":
    unittest.main()
