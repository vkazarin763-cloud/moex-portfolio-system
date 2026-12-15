import unittest
from datetime import datetime, timezone

from research.carver_moex.universe_selector import select_liquid_contracts


class Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


class Session:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        return Response(self.payload)


class UniverseSelectorTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
        self.payload = {
            "securities": {
                "columns": ["SECID", "SHORTNAME"],
                "data": [
                    ["SIZ6", "Si futures"], ["SIH7", "Si futures next"],
                    ["GDZ6", "Gold futures"], ["BTCZ6", "Bitcoin futures"],
                    ["STALEZ6", "Stale futures"], ["EuZ6", "Euro futures"],
                ],
            },
            "marketdata": {
                "columns": [
                    "SECID", "LAST", "NUMTRADES", "VOLTODAY", "VALTODAY",
                    "OPENPOSITION", "UPDATETIME",
                ],
                "data": [
                    ["SIZ6", 83000, 2000, 1000, 9000000, 5000, "2026-12-14 14:55:00"],
                    ["SIH7", 83100, 1500, 900, 8000000, 4000, "2026-12-14 14:55:00"],
                    ["GDZ6", 3600, 1000, 200, 7000000, 1000, "2026-12-14 14:54:00"],
                    ["BTCZ6", 50000, 9000, 5000, 99000000, 2000, "2026-12-14 14:55:00"],
                    ["STALEZ6", 100, 5000, 1000, 5000000, 1000, "2026-12-14 13:00:00"],
                    ["EMPTYZ6", 100, 0, 0, 0, 0, "2026-12-14 14:55:00"],
                    ["EuZ6", 90, 500, 300, 6000000, 1000, "2026-12-14 14:55:00"],
                ],
            },
        }

    def test_filters_stale_crypto_and_empty_and_deduplicates_expiries(self):
        session = Session(self.payload)
        result = select_liquid_contracts(
            limit=10, min_trades=100, max_quote_age_minutes=20,
            now=self.now, session=session,
        )
        self.assertEqual([x["secid"] for x in result["selected"]], ["SIZ6", "GDZ6", "EuZ6"])
        self.assertEqual(result["underlying_count_after_deduplication"], 3)
        self.assertEqual(result["rejected_counts"]["crypto"], 1)
        self.assertEqual(result["rejected_counts"]["stale_or_missing_timestamp"], 1)
        self.assertEqual(result["rejected_counts"]["no_trades"], 1)
        # MOEX has mixed-case SECIDs; preserve the exact exchange identifier.
        self.assertEqual(result["selected"][0]["secid"], "SIZ6")
        self.assertIn("EuZ6", [item["secid"] for item in result["selected"]])
        self.assertEqual(len(session.calls), 1)

    def test_respects_limit_and_rejects_invalid_limit(self):
        session = Session(self.payload)
        result = select_liquid_contracts(
            limit=1, now=self.now, session=session,
        )
        self.assertEqual(len(result["selected"]), 1)
        with self.assertRaises(ValueError):
            select_liquid_contracts(limit=0, now=self.now, session=session)


if __name__ == "__main__":
    unittest.main()
