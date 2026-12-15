import unittest

from research.carver_moex.roll_audit import audit_expiry_pair, audit_roll_calendar


class RollAuditTests(unittest.TestCase):
    def setUp(self):
        self.old = {"secid": "SiH6", "expiry_date": "2026-03-19"}
        self.new = {"secid": "SiM6", "expiry_date": "2026-06-18"}
        self.old_bars = [
            {"begin": "2026-03-10", "close": 90, "volume": 120},
            {"begin": "2026-03-11", "close": 91, "volume": 100},
            {"begin": "2026-03-12", "close": 92, "volume": 80},
        ]
        self.new_bars = [
            {"begin": "2026-03-10", "close": 95, "volume": 90},
            {"begin": "2026-03-11", "close": 96, "volume": 110},
            {"begin": "2026-03-12", "close": 97, "volume": 130},
        ]

    def test_detects_two_session_volume_crossover_and_price_gap(self):
        result = audit_expiry_pair(
            self.old, self.new, self.old_bars, self.new_bars,
            volume_crossover_sessions=2,
        )
        self.assertEqual(result["volume_crossover_candidate"], "2026-03-12")
        self.assertEqual(result["proposed_roll_date"], "2026-03-12")
        self.assertAlmostEqual(result["same_day_price_gap"]["absolute"], 5)
        self.assertEqual(result["overlap_sessions"], 3)

    def test_falls_back_to_expiry_buffer_when_no_crossover(self):
        new = [dict(row, volume=10) for row in self.new_bars]
        result = audit_expiry_pair(self.old, self.new, self.old_bars, new,
                                   expiry_buffer_days=5)
        self.assertIsNone(result["volume_crossover_candidate"])
        self.assertEqual(result["proposed_roll_date"], "2026-03-12")
        self.assertIn("observed overlapping trading session", result["roll_rule"])

    def test_requires_verified_expiry_dates_and_order(self):
        with self.assertRaises(ValueError):
            audit_expiry_pair({"secid": "SiH6"}, self.new, [], [])
        with self.assertRaises(ValueError):
            audit_expiry_pair(self.new, self.old, [], [])

    def test_rejects_duplicate_dates(self):
        with self.assertRaises(ValueError):
            audit_expiry_pair(self.old, self.new, self.old_bars + [self.old_bars[0]],
                              self.new_bars)

    def test_calendar_requires_two_expiries(self):
        with self.assertRaises(ValueError):
            audit_roll_calendar({"contracts": [self.old], "daily_bars": {}})


if __name__ == "__main__":
    unittest.main()
