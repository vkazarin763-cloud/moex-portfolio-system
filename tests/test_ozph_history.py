import hashlib
from datetime import date
import unittest

from portfolio_engine.fundamentals import expectations as e
from portfolio_engine.fundamentals.research_overview import overview


class HistoricalOnly(unittest.TestCase):
    def setUp(self):
        raw = (e.ROOT / "ozph/20261230.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "1c22ba1458ba39c814e81d54cdf3eced5e325d71fd83300e17c1898b0ea92cb0")
        self.packet = e.strict_json(raw)

    def test_no_contemporaneous_read(self):
        panel = self.packet["consensus"]
        for actual in self.packet["actuals"]:
            period = actual["period"]
            forecast = panel["table"][period]
            self.assertLess(panel["published_day"], actual["published_day"])
            for source in (panel,actual):
                self.assertIsNone(source["original_known_at"])
                self.assertGreater(e.parse_clock(source["observed"]).date(),
                                   date.fromisoformat(actual["published_day"]))
            self.assertNotEqual(panel["scope"],actual["scope"])
            self.assertNotIn("adjusted_ebitda", forecast)
            self.assertNotIn("ebitda", actual)
        self.assertIsNone(self.packet["surprise"])

    def test_no_inferred_independence(self):
        panel = self.packet["consensus"]
        target = e.target("OZPH","revenue",panel["scope"],"bn","RUB","2024-01-01","2024-12-31")
        with self.assertRaisesRegex(ValueError,"independent panel required"):
            e.event(target,"consensus","published",panel["table"]["FY2024"]["revenue"],
                    panel["published_day"]+"T23:59:59+03:00",panel["url"],
                    observed=panel["observed"],count=panel["analysts"])

    def test_no_active_effect(self):
        p = self.packet
        self.assertEqual(p["status"],"HISTORICAL_ONLY")
        self.assertFalse(p["scored"] or p["entry_eligible"] or p["trade_enabled"])
        self.assertFalse(any(row["target"]["ticker"]=="OZPH" for row in e.data()))
        result = overview()
        # Digest measured on b6a403e before the packet was added.
        self.assertEqual(e.digest(result),"4e7ce015237296511280ec8c08685c2cc9caf6c68a2cbbe4fcda0cc6c2382bf2")
        card = result["scorecard"]
        self.assertEqual((card["registered"],card["pending"],card["scored"],card["review_candidates"]),
                         (10,10,0,0))
