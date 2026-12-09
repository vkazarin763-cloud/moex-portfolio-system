import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from signal_hub.virtual_trade_report import build_report, previous_business_report_time


class VirtualTradeReportTests(unittest.TestCase):
    def test_monday_report_uses_friday_cutoff(self):
        monday = datetime(2026, 12, 7, 2, 40, tzinfo=timezone.utc)
        cutoff = previous_business_report_time(monday)
        self.assertEqual(cutoff.isoformat(), "2026-12-04T05:40:00+03:00")

    def test_report_contains_open_closed_and_directional_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "signals.sqlite3"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE virtual_trades (
                    signal_id TEXT, instrument TEXT, direction TEXT, opened_at TEXT,
                    entry_price REAL, latest_at TEXT, latest_price REAL,
                    gross_return_pct REAL, status TEXT, exit_at TEXT, exit_reason TEXT
                );
                INSERT INTO virtual_trades VALUES
                    ('a','SBER@MISX','LONG','2026-12-06T08:00:00+00:00',100,
                     '2026-12-06T09:00:00+00:00',102,2,'open',NULL,NULL),
                    ('b','SiZ6@RTSX','SHORT','2026-12-06T08:00:00+00:00',90000,
                     '2026-12-06T09:00:00+00:00',89100,1,'closed',
                     '2026-12-06T09:00:00+00:00','take_profit');
            """)
            db.commit()
            db.close()
            report = build_report(
                str(path), datetime(2026, 12, 7, 2, 40, tzinfo=timezone.utc)
            )
            self.assertIn("Открыто сейчас: 1", report)
            self.assertIn("SBER@MISX LONG", report)
            self.assertIn("Закрыто всего: 1", report)
            self.assertIn("SiZ6@RTSX SHORT", report)
            self.assertIn("Доходность валовая", report)


    def test_stale_open_quote_is_not_reported_as_current_zero_return(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "signals.sqlite3"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE virtual_trades (
                    signal_id TEXT, instrument TEXT, direction TEXT, opened_at TEXT,
                    entry_price REAL, latest_at TEXT, latest_price REAL,
                    gross_return_pct REAL, status TEXT, exit_at TEXT, exit_reason TEXT
                );
                INSERT INTO virtual_trades VALUES
                    ('stale','SBER@MISX','LONG','2026-12-07T08:00:00+00:00',100,
                     '2026-12-07T09:00:00+00:00',100,0,'open',NULL,NULL);
            """)
            db.commit()
            db.close()
            report = build_report(
                str(path), datetime(2026, 12, 8, 6, 40, tzinfo=timezone.utc)
            )
            self.assertIn("доходность сейчас н/д (котировка устарела)", report)
            self.assertIn("возраст 21.7 ч", report)
            self.assertIn("Сумма доходностей открытых по актуальным котировкам: н/д", report)


    def test_report_includes_provider_reported_daily_ai_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "signals.sqlite3"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE virtual_trades (
                    signal_id TEXT, instrument TEXT, direction TEXT, opened_at TEXT,
                    entry_price REAL, latest_at TEXT, latest_price REAL,
                    gross_return_pct REAL, status TEXT, exit_at TEXT, exit_reason TEXT
                );
                CREATE TABLE agent_token_usage (
                    run_id TEXT, recorded_at TEXT, provider TEXT, requests INTEGER,
                    usage_missing_requests INTEGER, prompt_tokens INTEGER,
                    completion_tokens INTEGER, total_tokens INTEGER,
                    PRIMARY KEY(run_id, provider)
                );
                INSERT INTO agent_token_usage VALUES
                    ('run-1','2026-12-07T01:00:00+00:00','groq',2,0,400,100,500),
                    ('run-1','2026-12-07T01:00:00+00:00','gigachat',1,1,NULL,NULL,NULL);
            """)
            db.commit()
            db.close()
            report = build_report(
                str(path), datetime(2026, 12, 7, 2, 40, tzinfo=timezone.utc)
            )
            self.assertIn("РАСХОД AI-ТОКЕНОВ С НАЧАЛА СУТОК (МСК)", report)
            self.assertIn("Groq: 2 запросов · вход 400 · выход 100 · всего 500 токенов", report)
            self.assertIn("GigaChat: 1 запросов", report)
            self.assertIn("без статистики API: 1", report)
            self.assertIn("Итого токенов: 500", report)


if __name__ == "__main__":
    unittest.main()
