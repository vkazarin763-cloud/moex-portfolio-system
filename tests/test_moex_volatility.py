import unittest

from signal_hub.moex_volatility import (
    _market_leaders,
    map_moex_leaders_to_finam,
    prioritize_rotating_sample,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.payload)


class MoexVolatilityTests(unittest.TestCase):
    def test_market_leaders_rank_by_intraday_range_and_require_activity(self):
        payload = {
            "securities": {
                "columns": ["SECID", "PREVPRICE"],
                "data": [["AAA", 100], ["BBB", 100], ["QUIET", 100]],
            },
            "marketdata": {
                "columns": ["SECID", "LAST", "HIGH", "LOW", "OPEN", "NUMTRADES", "VOLTODAY", "VALTODAY"],
                "data": [
                    ["AAA", 102, 105, 99, 100, 10, 100, 10000],
                    ["BBB", 100, 103, 97, 100, 20, 200, 20000],
                    ["QUIET", 100, 110, 90, 100, 0, 0, 0],
                ],
            },
        }
        session = FakeSession(payload)
        leaders = _market_leaders(session, "/test", "shares", 10)
        self.assertEqual([item["secid"] for item in leaders], ["BBB", "AAA"])
        self.assertEqual(leaders[0]["range_pct"], 6.0)
        self.assertIn("iss.only", session.calls[0][1]["params"])

    def test_futures_require_positive_open_interest(self):
        payload = {
            "securities": {
                "columns": ["SECID", "PREVSETTLEPRICE"],
                "data": [["SI-3.27", 90000], ["BAD-3.27", 90000]],
            },
            "marketdata": {
                "columns": ["SECID", "LAST", "HIGH", "LOW", "OPEN", "NUMTRADES", "VOLTODAY", "OPENPOSITION"],
                "data": [
                    ["SI-3.27", 91000, 92000, 89000, 90000, 10, 100, 5000],
                    ["BAD-3.27", 91000, 92000, 89000, 90000, 10, 100, 0],
                ],
            },
        }
        leaders = _market_leaders(FakeSession(payload), "/test", "futures", 10)
        self.assertEqual([item["secid"] for item in leaders], ["SI-3.27"])

    def test_exact_finam_identity_mapping_for_shares_and_futures(self):
        assets = [
            {"ticker": "SBER", "mic": "MISX", "type": "EQUITIES"},
            {"ticker": "SiH7", "name": "Si-3.27", "mic": "RTSX", "type": "FUTURES"},
            {"ticker": "OLD", "name": "Si-3.27", "mic": "RTSX", "type": "FUTURES", "is_archived": True},
        ]
        shares = map_moex_leaders_to_finam([{"secid": "SBER"}], assets, "shares")
        futures = map_moex_leaders_to_finam([{"secid": "Si-3.27"}], assets, "futures")
        self.assertEqual(shares, ["SBER@MISX"])
        self.assertEqual(futures, ["SiH7@RTSX"])

    def test_moex_discovery_preserves_endpoint_failure_reasons(self):
        from signal_hub.moex_volatility import fetch_moex_volatility_leaders
        class BrokenSession:
            def get(self, url, **kwargs):
                raise RuntimeError("MOEX endpoint unavailable")
        result = fetch_moex_volatility_leaders(session=BrokenSession())
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("MOEX endpoint unavailable", result["shares"]["reason"])
        self.assertIn("MOEX endpoint unavailable", result["futures"]["reason"])

    def test_priority_does_not_remove_rotating_universe(self):
        result = prioritize_rotating_sample(
            ["A@RTSX", "B@RTSX", "C@RTSX"],
            ["C@RTSX", "A@RTSX"],
            3,
        )
        self.assertEqual(result, ["C@RTSX", "A@RTSX", "B@RTSX"])


if __name__ == "__main__":
    unittest.main()
