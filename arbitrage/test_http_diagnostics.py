"""Offline HTTP diagnostics: no real authentication, market request or write."""
import io
import json
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from arbitrage import continuous, finam_probe


def failed(code, retry=None):
    headers = {} if retry is None else {"Retry-After": retry}
    return HTTPError("https://example.invalid/private", code, "sensitive body", headers, None)


class HttpDiagnosticsTests(unittest.TestCase):
    def test_allowed_requests_have_fixed_categories(self):
        cases = [
            ("/v1/sessions", {"secret": "fake-secret"}, "auth"),
            ("/v1/sessions/details", {"token": "fake-token"}, "session_details"),
            ("/v1/assets/all?only_active=true&cursor=1234", {"token": "fake-token"}, "catalog"),
            ("/v1/assets/SBERF@RTSX?account_id=nonpublic", {"token": "fake-token"}, "asset_spec"),
            ("/v1/assets/SBERF@RTSX/params?account_id=nonpublic", {"token": "fake-token"}, "asset_params"),
            ("/v1/instruments/SBER@MISX/orderbook", {"token": "fake-token"}, "orderbook"),
        ]
        for path, args, expected in cases:
            with self.subTest(expected=expected), patch.object(finam_probe, "build_opener") as build:
                build.return_value.open.side_effect = failed(403)
                with self.assertRaises(HTTPError) as caught:
                    finam_probe.request(path, **args)
                diagnostic = finam_probe.http_diagnostic(caught.exception)
                self.assertEqual(diagnostic["http_stage"], expected)
                output = json.dumps(diagnostic)
                for private in ("fake-", "nonpublic", "private", "sensitive body", "1234", "https://"):
                    self.assertNotIn(private, output)

    def test_classification_retry_floor_and_header(self):
        cases = [(401, None, "auth_or_permission", 120),
                 (403, None, "auth_or_permission", 120),
                 (429, None, "rate_limited", 60),
                 (429, "180", "rate_limited", 180),
                 (429, "001", "rate_limited", 60),
                 (429, "not-a-number", "rate_limited", 60),
                 (429, "9" * 100, "rate_limited", 86400),
                 (503, "100", "upstream_server", 100),
                 (500, None, "upstream_server", 30),
                 (404, None, "other_http", 30)]
        for code, retry, category, floor in cases:
            with self.subTest(code=code, retry=retry):
                d = finam_probe.http_diagnostic(failed(code, retry))
                self.assertEqual(d, dict(http_status=code, http_stage="unknown",
                                         http_category=category,
                                         http_retry_floor_seconds=floor))
        e = failed(401)
        e.market_endpoint_class = "raw potentially private endpoint"
        self.assertEqual(finam_probe.http_diagnostic(e)["http_stage"], "unknown")

    def test_final_and_live_snapshot_with_session_clipped_delay(self):
        err = failed(429, "180")
        err.market_endpoint_class = "catalog"
        clock = [0.0]
        output = io.StringIO()
        writes = []
        folder = MagicMock()
        def sleep(seconds):
            clock[0] += seconds
        def atomic(path, value):
            writes.append(value.copy())
        with (patch.object(continuous.time, "monotonic", lambda: clock[0]),
              patch.object(continuous.time, "sleep", side_effect=sleep) as sleeper,
              patch.object(continuous.os, "statvfs",
                           return_value=SimpleNamespace(f_bavail=2097152, f_frsize=4096)),
              patch.object(continuous, "atomic_json", side_effect=atomic),
              patch.object(continuous, "capture", side_effect=err) as capture,
              redirect_stdout(output)):
            continuous.run_locked(folder, 181)
        self.assertEqual(capture.call_count, 2)
        self.assertEqual([x.args[0] for x in sleeper.call_args_list], [180, 1])
        reports = [r for r in writes if r.get("http_status") == 429]
        self.assertEqual(len(reports), 4)  # two final + two live snapshots
        self.assertTrue(all(r["trade_enabled"] is False and
                            r["http_stage"] == "catalog" and r["strict_rows"] == 0
                            for r in reports))
        self.assertIn("HTTP_STATUS 429 STAGE catalog", output.getvalue())
        self.assertNotIn("sensitive body", output.getvalue())


if __name__ == "__main__":
    unittest.main()
