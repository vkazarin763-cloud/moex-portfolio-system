import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from signal_hub.ledger import Ledger
from signal_hub import telegram_notifier as notifier


class TelegramNotifierTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "signals.sqlite3")
        self.ledger = Ledger(self.db_path)
        now = datetime.now(timezone.utc).isoformat()
        signal = {
            "signal_id": "signal-1",
            "source": "feed-a",
            "source_url": "https://example.test/a",
            "author": "author-a",
            "published_at": now,
            "collected_at": now,
            "instrument": "SBER@MISX",
            "direction": "LONG",
            "horizon": "intraday",
            "timeframe": "H1",
            "entry_text": "market",
            "entry_price": None,
            "stop_price": None,
            "target_prices": [],
            "raw_text": "SBER LONG signal",
            "completeness": "complete",
            "parse_notes": [],
        }
        self.ledger.save_signal(signal)
        corroborating = {**signal, "source": "feed-b",
                         "source_url": "https://example.test/b"}
        self.ledger.save_signal(corroborating)
        self.ledger.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_digest_is_queued_then_sent_once(self):
        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                changed = notifier._evaluate_pending(db, set())
                self.assertEqual(changed, 1)
                row = db.execute(
                    "SELECT decision,score,status FROM telegram_notification_state "
                    "WHERE signal_id='signal-1'"
                ).fetchone()
                self.assertEqual(tuple(row), ("digest", 50, "queued"))
                with patch.object(notifier, "_send") as send:
                    self.assertEqual(notifier._dispatch_digest(db), 1)
                    self.assertEqual(notifier._dispatch_digest(db), 0)
                    send.assert_called_once()
                status = db.execute(
                    "SELECT status FROM telegram_notification_state WHERE signal_id='signal-1'"
                ).fetchone()[0]
                self.assertEqual(status, "sent")
            finally:
                db.close()

    def test_futures_verification_fails_closed_without_finam_secret(self):
        with patch.dict(os.environ, {"FINAM_API_SECRET": ""}):
            self.assertEqual(notifier._verified_futures(), set())


if __name__ == "__main__":
    unittest.main()
