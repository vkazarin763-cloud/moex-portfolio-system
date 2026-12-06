import sqlite3
import tempfile
import unittest
from pathlib import Path

from signal_hub.parser import parse_signal, target_parse_status
from signal_hub.virtual_trade_report import build_report


class ProviderTakeProfitAuditTests(unittest.TestCase):
    def test_numbered_russian_take_labels_do_not_turn_index_into_price(self):
        item = parse_signal(
            "telegram", "u",
            "$SBER LONG тейк 1: 265 тейк 2: 275 интрадей",
        )
        self.assertEqual(item.target_prices, [265.0, 275.0])

    def test_hash_numbered_tp_labels_are_parsed(self):
        item = parse_signal(
            "telegram", "u",
            "$SBER LONG TP #1 — 265 TP #2 — 275 интрадей",
        )
        self.assertEqual(item.target_prices, [265.0, 275.0])

    def test_take_profit_on_price_form_is_parsed(self):
        item = parse_signal(
            "telegram", "u",
            "$SBER LONG тейк на 265 take profit 275 интрадей",
        )
        self.assertEqual(item.target_prices, [265.0, 275.0])

    def test_target_evidence_is_classified_without_guessing(self):
        self.assertEqual(target_parse_status("SBER LONG TP1: 265", [265.0]), "recognized")
        self.assertEqual(
            target_parse_status("SBER LONG тейк на уровне сопротивления", []),
            "marker_unparsed",
        )
        self.assertEqual(
            target_parse_status("SBER LONG вход 250 стоп 240", []),
            "no_target_marker",
        )

    def test_daily_report_shows_provider_parse_audit_when_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.sqlite"
            db = sqlite3.connect(path)
            db.execute("""
                CREATE TABLE virtual_trades (
                    signal_id TEXT, instrument TEXT, direction TEXT,
                    opened_at TEXT, entry_price REAL, latest_at TEXT,
                    latest_price REAL, gross_return_pct REAL, status TEXT,
                    exit_at TEXT, exit_reason TEXT
                )
            """)
            db.execute("""
                CREATE TABLE source_take_profit_audit (
                    source TEXT PRIMARY KEY, observed_at TEXT NOT NULL,
                    candidates INTEGER NOT NULL, actionable INTEGER NOT NULL,
                    with_targets INTEGER NOT NULL, without_target_marker INTEGER NOT NULL,
                    marker_unparsed INTEGER NOT NULL,
                    rejected_missing_instrument INTEGER NOT NULL,
                    rejected_invalid_direction INTEGER NOT NULL,
                    rejected_unsupported_market INTEGER NOT NULL
                )
            """)
            db.execute("""
                INSERT INTO source_take_profit_audit VALUES
                ('telegram-futures','2026-12-06T10:00:00+00:00',
                 12,5,2,7,3,4,3,0)
            """)
            db.commit()
            db.close()

            report = build_report(str(path))
            self.assertIn("АУДИТ ТЕЙКОВ ПО ПОСТАВЩИКАМ", report)
            self.assertIn("telegram-futures", report)
            self.assertIn("маркер есть, цена не распознана 3", report)
            self.assertIn("изображения и скрытый/не загруженный текст", report)


if __name__ == "__main__":
    unittest.main()
