import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from signal_hub.ledger import Ledger
from signal_hub.parser import parse_signal


class StaleSignalEntryProtectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name) / "signals.sqlite")
        self.now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def add_signal(self, published_at):
        signal = parse_signal(
            "telegram", "https://example.test/signal", "$SBER LONG интрадей",
            published_at=published_at,
        )
        self.ledger.save_signal(signal.to_dict())
        return signal.signal_id

    def test_signal_older_than_72_hours_is_quarantined_before_sync(self):
        signal_id = self.add_signal("2026-12-02T11:59:59+00:00")
        result = self.ledger.quarantine_stale_pending_signals(self.now)
        self.assertEqual(result["stale_signals_quarantined"], 1)
        self.assertIn("older than 72 hours",
                      self.ledger.paper_tracking_exclusion_reason(signal_id))
        self.assertEqual(self.ledger.pending_virtual_signals(), [])

    def test_signal_exactly_72_hours_old_remains_eligible(self):
        signal_id = self.add_signal("2026-12-02T12:00:00+00:00")
        result = self.ledger.quarantine_stale_pending_signals(self.now)
        self.assertEqual(result["stale_signals_quarantined"], 0)
        self.assertIsNone(self.ledger.paper_tracking_exclusion_reason(signal_id))
        self.assertEqual(len(self.ledger.pending_virtual_signals()), 1)

    def test_open_virtual_trade_rejects_stale_signal_even_if_called_directly(self):
        signal_id = self.add_signal("2026-12-02T11:59:59+00:00")
        opened = self.ledger.open_virtual_trade(
            signal_id, self.now.isoformat(), 250.0, "test"
        )
        self.assertFalse(opened)
        self.assertIn("older than 72 hours",
                      self.ledger.paper_tracking_exclusion_reason(signal_id))

    def test_future_publication_timestamp_is_quarantined(self):
        signal_id = self.add_signal("2026-12-05T12:00:01+00:00")
        result = self.ledger.quarantine_stale_pending_signals(self.now)
        self.assertEqual(result["future_timestamp_signals_quarantined"], 1)
        self.assertIn("Future publication timestamp",
                      self.ledger.paper_tracking_exclusion_reason(signal_id))

    def test_invalid_publication_timestamp_is_quarantined(self):
        signal = parse_signal(
            "telegram", "https://example.test/invalid", "$SBER LONG интрадей",
            published_at="2026-12-05T11:00:00+00:00",
        )
        payload = signal.to_dict()
        payload["published_at"] = "not-a-timestamp"
        self.ledger.save_signal(payload)
        result = self.ledger.quarantine_stale_pending_signals(self.now)
        self.assertEqual(result["invalid_timestamp_signals_quarantined"], 1)


if __name__ == "__main__":
    unittest.main()
