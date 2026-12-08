from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from signal_hub.ledger import Ledger
from signal_hub.public_signal_feed import build_public_feed


NOW = datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc)


class PublicSignalFeedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "signals.sqlite3"
        self.ledger = Ledger(self.db_path)

    def tearDown(self):
        self.ledger.close()
        self.temp.cleanup()

    def save(self, **overrides):
        signal = {
            "signal_id": "sig-001",
            "source": "public-source",
            "source_url": "https://example.com/post",
            "author": "must-not-be-exported",
            "published_at": "2026-12-06T07:30:00Z",
            "collected_at": "2026-12-06T07:31:00Z",
            "instrument": "SBER@MISX",
            "direction": "LONG",
            "horizon": "intraday",
            "timeframe": "H1",
            "entry_price": 278.5,
            "stop_price": 270.0,
            "target_prices": [290.0, 295.0],
            "raw_text": "private raw post text must not be exported",
            "completeness": "complete",
            "parse_notes": [],
        }
        signal.update(overrides)
        signal["raw_text"] = overrides.get("raw_text", f"raw post for {signal['signal_id']}")
        self.ledger.save_signal(signal)

    def test_exports_only_whitelisted_fields_and_fresh_long_short(self):
        self.save()
        self.save(signal_id="sig-002", instrument="Si-3.27@FORTS", direction="SHORT")
        feed = build_public_feed(self.db_path, now=NOW)

        self.assertEqual(feed["schema_version"], 1)
        self.assertEqual(feed["signal_count"], 2)
        self.assertEqual({s["direction"] for s in feed["signals"]}, {"LONG", "SHORT"})
        item = next(s for s in feed["signals"] if s["signal_id"] == "sig-001")
        self.assertEqual(item["instrument_type"], "stock")
        self.assertEqual(item["target_prices"], [290.0, 295.0])
        self.assertNotIn("raw_text", item)
        self.assertNotIn("author", item)
        self.assertNotIn("source_url", item)

    def test_uses_collected_timestamp_when_publication_time_missing(self):
        self.save(published_at=None, collected_at="2026-12-06T07:00:00Z")
        feed = build_public_feed(self.db_path, now=NOW)
        self.assertEqual(feed["signal_count"], 1)
        self.assertEqual(feed["signals"][0]["signal_created_at"], "2026-12-06T07:00:00Z")

    def test_excludes_stale_future_malformed_and_unqualified_signals(self):
        self.save()
        self.save(signal_id="stale", published_at="2026-12-01T00:00:00Z")
        self.save(signal_id="future", published_at="2026-12-06T09:00:00Z")
        self.save(signal_id="bad-symbol", instrument="SBER")
        feed = build_public_feed(self.db_path, now=NOW)
        self.assertEqual([s["signal_id"] for s in feed["signals"]], ["sig-001"])

    def test_excludes_option_ideas_and_paper_tracking_exclusions(self):
        self.save(signal_id="option")
        self.ledger.db.execute(
            "INSERT INTO option_ideas (signal_id, underlying_symbol, option_type, strike, expiration_date, action, option_symbol) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("option", "SBER", "call", 300, "2026-12-25", "buy", None),
        )
        self.save(signal_id="excluded")
        self.ledger.db.execute(
            "INSERT INTO paper_tracking_exclusions (signal_id, reason) VALUES (?, ?)",
            ("excluded", "test exclusion"),
        )
        self.ledger.db.commit()
        feed = build_public_feed(self.db_path, now=NOW)
        self.assertEqual(feed["signal_count"], 0)

    def test_feed_contains_no_raw_post_or_author_metadata(self):
        self.save()
        encoded = json.dumps(build_public_feed(self.db_path, now=NOW))
        self.assertNotIn("private raw post text", encoded)
        self.assertNotIn("must-not-be-exported", encoded)
        self.assertNotIn("example.com", encoded)


if __name__ == "__main__":
    unittest.main()
