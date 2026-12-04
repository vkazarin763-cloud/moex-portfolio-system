import tempfile
import unittest
from pathlib import Path

from signal_hub.ledger import Ledger
from signal_hub.parser import parse_signal


class SignalParserTests(unittest.TestCase):
    def test_incomplete_ideas_are_preserved(self):
        item = parse_signal("telegram", "https://t.me/example/1", "SBER LONG")
        self.assertEqual(item.direction, "LONG")
        self.assertEqual(item.instrument, "SBER@MISX")
        self.assertEqual(item.completeness, "incomplete")

    def test_short_medium_long_horizons(self):
        self.assertEqual(parse_signal("x", "u", "GAZP SHORT интрадей").horizon, "short")
        self.assertEqual(parse_signal("x", "u", "LKOH LONG среднесрок").horizon, "medium")
        self.assertEqual(parse_signal("x", "u", "SBER LONG долгосрок").horizon, "long")


class VirtualLedgerTests(unittest.TestCase):
    def test_entry_cannot_precede_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u", "SBER LONG среднесрок",
                                  published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            self.assertFalse(ledger.open_virtual_trade(signal.signal_id,
                "2026-12-04T09:59:00+00:00", 250, "test"))
            self.assertTrue(ledger.open_virtual_trade(signal.signal_id,
                "2026-12-04T10:01:00+00:00", 251, "test"))
            ledger.mark_to_market("SBER@MISX", "2026-12-04T11:00:00+00:00", 253, "test")
            report = ledger.report()
            self.assertEqual(report["virtual_trades_total"], 1)
            ledger.close()


if __name__ == "__main__":
    unittest.main()
