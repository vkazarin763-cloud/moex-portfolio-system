import os
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone

from signal_hub.market_context import fetch_market_context


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, *, sector_falling=False, no_members=False, fail=False):
        self.sector_falling = sector_falling
        self.no_members = no_members
        self.fail = fail
        self.calls = []
        self.closed = False

    def get(self, url, params, timeout, verify=True):
        self.calls.append((url, params, verify))
        if self.fail:
            raise RuntimeError("MOEX unavailable")
        if "/history/" in url:
            index_id = url.rsplit("/", 1)[-1].split(".", 1)[0]
            falling = index_id == "MOEXOG" and self.sector_falling
            today = datetime(2026, 12, 9, tzinfo=timezone.utc).date()
            rows = []
            for index in range(65):
                stamp = today - timedelta(days=65 - index)
                close = (200.0 - index) if falling else (100.0 + index)
                rows.append({"TRADEDATE": stamp.isoformat(), "CLOSE": close})
            return FakeResponse({
                "history": {
                    "columns": ["TRADEDATE", "CLOSE"],
                    "data": [[row["TRADEDATE"], row["CLOSE"]] for row in rows],
                }
            })
        if "/analytics/" in url:
            index_id = url.rsplit("/", 1)[-1].split(".", 1)[0]
            members = ["SBER"] if index_id == "MOEXOG" and not self.no_members else []
            return FakeResponse({
                "analytics": {
                    "columns": ["SECID"],
                    "data": [[symbol] for symbol in members],
                }
            })
        raise AssertionError(f"Unexpected MOEX URL: {url}")

    def close(self):
        self.closed = True


class MarketContextTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)

    def test_moex_requests_use_pinned_ca_bundle_when_configured(self):
        session = FakeSession()
        with patch.dict(os.environ, {"MOEX_CA_BUNDLE": "/tmp/pinned-moex-root.pem"}):
            fetch_market_context(
                [{"signal_id": "stock-ca", "instrument": "SBER@MISX", "direction": "LONG"}],
                now=self.now,
                session=session,
            )
        self.assertTrue(session.calls)
        self.assertTrue(all(call[2] == "/tmp/pinned-moex-root.pem" for call in session.calls))

    def test_stock_uses_broad_and_official_sector_index_context(self):
        session = FakeSession()
        result = fetch_market_context(
            [{"signal_id": "stock-1", "instrument": "SBER@MISX", "direction": "LONG"}],
            now=self.now,
            session=session,
        )
        context = result["by_signal_id"]["stock-1"]
        self.assertTrue(context["reliable"])
        self.assertTrue(context["aligned"])
        self.assertEqual(context["market"]["direction"], "UP")
        self.assertEqual(context["sector"]["index"], "MOEXOG")
        self.assertEqual(result["diagnostics"]["history_indexes_checked"], 2)
        self.assertEqual(result["diagnostics"]["membership_indexes_checked"], 10)

    def test_mixed_market_and_sector_context_is_uncertain_not_reject(self):
        session = FakeSession(sector_falling=True)
        result = fetch_market_context(
            [{"signal_id": "stock-2", "instrument": "SBER@MISX", "direction": "LONG"}],
            now=self.now,
            session=session,
        )
        context = result["by_signal_id"]["stock-2"]
        self.assertTrue(context["reliable"])
        self.assertIsNone(context["aligned"])

    def test_stock_without_verified_sector_is_not_vetoed_by_broad_index_alone(self):
        session = FakeSession(no_members=True)
        result = fetch_market_context(
            [{"signal_id": "stock-unknown", "instrument": "SBER@MISX", "direction": "SHORT"}],
            now=self.now,
            session=session,
        )
        context = result["by_signal_id"]["stock-unknown"]
        self.assertTrue(context["reliable"])
        self.assertIsNone(context["aligned"])
        self.assertIsNone(context["sector"])

    def test_futures_use_broad_market_context_without_guessed_sector(self):
        session = FakeSession()
        result = fetch_market_context(
            [{"signal_id": "future-1", "instrument": "SRZ6@RTSX", "direction": "SHORT"}],
            now=self.now,
            session=session,
        )
        context = result["by_signal_id"]["future-1"]
        self.assertTrue(context["reliable"])
        self.assertIsNone(context["aligned"])
        self.assertEqual(context["instrument_class"], "futures")
        self.assertIsNone(context["sector"])
        self.assertEqual(result["diagnostics"]["membership_indexes_checked"], 0)

    def test_transient_moex_connection_error_is_retried(self):
        class FlakySession(FakeSession):
            def __init__(self):
                super().__init__()
                self.attempts = 0

            def get(self, url, params, timeout, verify=True):
                self.attempts += 1
                if self.attempts == 1:
                    import requests
                    raise requests.exceptions.ConnectionError("temporary TLS connection reset")
                return super().get(url, params, timeout, verify=verify)

        session = FlakySession()
        result = fetch_market_context(
            [{"signal_id": "stock-retry", "instrument": "SBER@MISX", "direction": "LONG"}],
            now=self.now,
            session=session,
        )
        self.assertEqual(session.attempts, 2)
        self.assertTrue(result["by_signal_id"]["stock-retry"]["reliable"])

    def test_missing_moex_data_fails_closed(self):
        session = FakeSession(fail=True)
        result = fetch_market_context(
            [{"signal_id": "stock-3", "instrument": "SBER@MISX", "direction": "LONG"}],
            now=self.now,
            session=session,
        )
        context = result["by_signal_id"]["stock-3"]
        self.assertFalse(context["reliable"])
        self.assertIsNone(context["aligned"])
        self.assertTrue(result["diagnostics"]["errors"])


if __name__ == "__main__":
    unittest.main()
