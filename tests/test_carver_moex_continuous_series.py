import unittest

from research.carver_moex.roll_audit import audit_expiry_pair, audit_roll_calendar
from research.carver_moex.continuous_series import build_back_adjusted_continuous_series


class RollAuditTests(unittest.TestCase):
    def setUp(self):
        self.old = {"secid": "SiH6", "expiry_date": "2026-03-19"}
        self.new = {"secid": "SiM6", "expiry_date": "2026-06-18"}
        self.old_bars = [
            {"begin": "2026-03-10", "close": 90, "volume": 120, "open": 89, "high": 92, "low": 88},
            {"begin": "2026-03-11", "close": 91, "volume": 100, "open": 90, "high": 93, "low": 89},
            {"begin": "2026-03-12", "close": 92, "volume": 80, "open": 91, "high": 94, "low": 90},
        ]
        self.new_bars = [
            {"begin": "2026-03-10", "close": 95, "volume": 90, "open": 94, "high": 97, "low": 93},
            {"begin": "2026-03-11", "close": 96, "volume": 110, "open": 95, "high": 98, "low": 94},
            {"begin": "2026-03-12", "close": 97, "volume": 130, "open": 96, "high": 99, "low": 95},
        ]

    def test_detects_two_session_volume_crossover_before_cutoff(self):
        result = audit_expiry_pair(self.old, self.new, self.old_bars, self.new_bars)
        self.assertEqual(result["volume_crossover_candidate"], "2026-03-12")
        self.assertIsNone(result["late_volume_crossover_rejected"])
        self.assertEqual(result["proposed_roll_date"], "2026-03-12")
        self.assertAlmostEqual(result["same_day_price_gap"]["absolute"], 5)

    def test_rejects_late_crossover_and_uses_safe_fallback(self):
        old = {"secid": "SiU5", "expiry_date": "2025-09-18"}
        new = {"secid": "SiZ5", "expiry_date": "2025-12-18"}
        dates = ["2025-09-12", "2025-09-15", "2025-09-16", "2025-09-17", "2025-09-18"]
        old_rows = [{"begin": d, "close": 100, "volume": 200} for d in dates]
        new_rows = [{"begin": d, "close": 105, "volume": 300 if d >= "2025-09-17" else 100} for d in dates]
        result = audit_expiry_pair(old, new, old_rows, new_rows)
        self.assertIsNone(result["volume_crossover_candidate"])
        self.assertEqual(result["late_volume_crossover_rejected"], "2025-09-18")
        self.assertEqual(result["proposed_roll_date"], "2025-09-12")
        self.assertIn("late volume crossover rejected", result["roll_rule"])

    def test_falls_back_to_observed_session_when_no_crossover(self):
        new = [dict(row, volume=10) for row in self.new_bars]
        result = audit_expiry_pair(self.old, self.new, self.old_bars, new)
        self.assertIsNone(result["volume_crossover_candidate"])
        self.assertEqual(result["proposed_roll_date"], "2026-03-12")

    def test_requires_verified_expiry_dates_and_order(self):
        with self.assertRaises(ValueError):
            audit_expiry_pair({"secid": "SiH6"}, self.new, [], [])
        with self.assertRaises(ValueError):
            audit_expiry_pair(self.new, self.old, [], [])

    def test_rejects_duplicate_dates(self):
        with self.assertRaises(ValueError):
            audit_expiry_pair(self.old, self.new, self.old_bars + [self.old_bars[0]], self.new_bars)

    def test_calendar_requires_two_expiries(self):
        with self.assertRaises(ValueError):
            audit_roll_calendar({"contracts": [self.old], "daily_bars": {}})

    def test_builds_unique_back_adjusted_series(self):
        contracts = [
            {"secid": "old", "expiry_date": "2026-03-19"},
            {"secid": "new", "expiry_date": "2026-06-18"},
        ]
        old = [
            {"begin": "2026-03-10", "open": 89, "high": 92, "low": 88, "close": 90, "volume": 100},
            {"begin": "2026-03-11", "open": 90, "high": 93, "low": 89, "close": 91, "volume": 100},
            {"begin": "2026-03-12", "open": 91, "high": 94, "low": 90, "close": 92, "volume": 100},
        ]
        new = [
            {"begin": "2026-03-11", "open": 94, "high": 97, "low": 93, "close": 95, "volume": 100},
            {"begin": "2026-03-12", "open": 95, "high": 98, "low": 94, "close": 97, "volume": 100},
            {"begin": "2026-03-13", "open": 96, "high": 99, "low": 95, "close": 98, "volume": 100},
        ]
        roll = {"roll_pairs": [{
            "outgoing_secid": "old", "incoming_secid": "new", "proposed_roll_date": "2026-03-12"
        }]}
        result = build_back_adjusted_continuous_series(contracts, {"old": old, "new": new}, roll)
        self.assertEqual(result["bar_count"], 4)
        self.assertEqual([x["date"] for x in result["bars"]], [
            "2026-03-10", "2026-03-11", "2026-03-12", "2026-03-13"
        ])
        self.assertEqual(result["bars"][1]["adjusted_close"], 96)
        self.assertEqual(result["bars"][2]["adjusted_close"], 97)


if __name__ == "__main__":
    unittest.main()
