import tempfile
import unittest
from pathlib import Path

from signal_hub.ledger import Ledger
from signal_hub.parser import parse_signal


class CleanPaperBaselineResetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name) / "signals.sqlite")

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def add_signal(self, suffix):
        signal = parse_signal(
            "telegram", f"https://example.test/{suffix}", "$SBER LONG интрадей",
            published_at="2026-12-05T10:00:00+00:00",
        )
        self.ledger.save_signal(signal.to_dict())
        return signal.signal_id

    def test_reset_archives_trades_quarantines_signals_and_clears_quotes(self):
        signal_id = self.add_signal("stock")
        self.assertTrue(self.ledger.open_virtual_trade(
            signal_id, "2026-12-05T10:01:00+00:00", 250.0, "test"
        ))
        self.ledger.add_price("SBER@MISX", "2026-12-05T10:01:00+00:00", 250.0, "test")

        result = self.ledger.archive_virtual_statistics()

        self.assertEqual(result["archived_virtual_trades"], 1)
        self.assertEqual(result["pre_reset_signals_quarantined"], 1)
        self.assertEqual(result["cleared_price_observations"], 1)
        self.assertEqual(self.ledger.open_trade_instruments(), [])
        self.assertEqual(self.ledger.pending_virtual_signals(), [])
        status = self.ledger.db.execute(
            "SELECT status FROM virtual_trades WHERE signal_id=?", (signal_id,)
        ).fetchone()[0]
        self.assertEqual(status, "archived")
        self.assertEqual(
            self.ledger.db.execute("SELECT COUNT(*) FROM price_observations").fetchone()[0],
            0,
        )

    def test_reset_archives_option_trades_and_queued_telegram_but_preserves_sent(self):
        signal_id = self.add_signal("option")
        self.ledger.db.execute(
            """INSERT INTO option_ideas
               (signal_id,underlying_symbol,option_type,strike,expiration_date,action,
                option_symbol,resolution_status)
               VALUES(?,?,?,?,?,?,?,?)""",
            (signal_id, "SBER", "CALL", 250.0, "2027-01-15", "BUY", "SBERC", "resolved"),
        )
        self.ledger.db.execute(
            """INSERT INTO option_virtual_trades
               (signal_id,option_symbol,action,opened_at,entry_premium,latest_at,
                latest_premium,gross_return_pct,status)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (signal_id, "SBERC", "BUY", "2026-12-05T10:01:00+00:00",
             10.0, "2026-12-05T10:02:00+00:00", 11.0, 10.0, "open"),
        )
        self.ledger.db.execute("""
            CREATE TABLE telegram_notification_state (
                signal_id TEXT PRIMARY KEY, decision TEXT NOT NULL, score INTEGER NOT NULL,
                status TEXT NOT NULL, message TEXT NOT NULL, updated_at TEXT NOT NULL,
                sent_at TEXT, last_error TEXT
            )
        """)
        self.ledger.db.executemany(
            """INSERT INTO telegram_notification_state
               (signal_id,decision,score,status,message,updated_at)
               VALUES(?,?,?,?,?,?)""",
            [
                (signal_id, "immediate", 80, "queued", "old queued", "2026-12-05T10:00:00Z"),
                ("already-sent", "immediate", 80, "sent", "sent", "2026-12-05T10:00:00Z"),
            ],
        )
        self.ledger.db.execute("""
            CREATE TABLE telegram_technical_cache (
                instrument TEXT PRIMARY KEY, fetched_at TEXT NOT NULL,
                long_h1 INTEGER NOT NULL, long_trend INTEGER NOT NULL,
                short_h1 INTEGER NOT NULL, short_trend INTEGER NOT NULL,
                details TEXT NOT NULL, last_error TEXT
            )
        """)
        self.ledger.db.execute(
            """INSERT INTO telegram_technical_cache VALUES(?,?,?,?,?,?,?,?)""",
            ("SBER@MISX", "2026-12-05T10:00:00Z", 1, 1, 1, 1, "{}", None),
        )
        self.ledger.db.commit()

        result = self.ledger.archive_virtual_statistics()

        self.assertEqual(result["archived_option_virtual_trades"], 1)
        self.assertEqual(result["archived_queued_telegram_notifications"], 1)
        option_status = self.ledger.db.execute(
            "SELECT status FROM option_virtual_trades WHERE signal_id=?", (signal_id,)
        ).fetchone()[0]
        self.assertEqual(option_status, "archived")
        statuses = dict(self.ledger.db.execute(
            "SELECT signal_id,status FROM telegram_notification_state"
        ).fetchall())
        self.assertEqual(statuses[signal_id], "archived")
        self.assertEqual(statuses["already-sent"], "sent")
        self.assertEqual(
            self.ledger.db.execute("SELECT COUNT(*) FROM telegram_technical_cache").fetchone()[0],
            0,
        )


if __name__ == "__main__":
    unittest.main()
