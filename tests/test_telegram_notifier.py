import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from signal_hub.ledger import Ledger
from signal_hub import telegram_notifier as notifier


class TelegramNotifierTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "signals.sqlite3")
        ledger = Ledger(self.db_path)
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
        ledger.save_signal(signal)
        ledger.save_signal({
            **signal,
            "source": "feed-b",
            "source_url": "https://example.test/b",
            "raw_text": "SBER LONG signal independently described by feed-b",
        })
        ledger.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_signal_timestamp_is_formatted_in_moscow_time(self):
        # 09:30 UTC is 12:30 in Moscow (UTC+3).
        self.assertEqual(
            notifier._format_moscow_time("2026-12-05T09:30:00+00:00"),
            "05.12.2026 12:30 МСК",
        )

    def test_message_includes_bare_ticker_verified_by_finam(self):
        class FakeFinam:
            def resolve_symbol(self, instrument):
                self.instrument = instrument
                return "MXZ6@RTSX"

        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                row = db.execute(
                    "SELECT * FROM signals WHERE signal_id='signal-1'"
                ).fetchone()
                client = FakeFinam()
                message = notifier._message(row, 70, "immediate", client)
                self.assertIn("Finam: MXZ6", message)
                self.assertIn("Горизонт: Внутри дня", message)
                self.assertEqual(client.instrument, "SBER@MISX")
            finally:
                db.close()

    def test_message_shows_finam_quote_without_using_it_as_entry_price(self):
        class FakeFinam:
            def resolve_symbol(self, instrument):
                return "SVZ6@RTSX"

            def latest_quote(self, instrument):
                self.instrument = instrument
                return {
                    "instrument": "SVZ6@RTSX",
                    "price": 46.25,
                    "observed_at": "2026-12-06T09:45:00+00:00",
                    "source": "Finam Trade API",
                }

        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                row = db.execute(
                    "SELECT * FROM signals WHERE signal_id='signal-1'"
                ).fetchone()
                client = FakeFinam()
                message = notifier._message(row, 55, "digest", client)
                self.assertIn("Сейчас: 46.25", message)
                self.assertNotIn("не является ценой входа", message)
                self.assertNotIn("нет корректной цены входа", message)
                self.assertIsNone(row["entry_price"])
                self.assertEqual(client.instrument, "SBER@MISX")
            finally:
                db.close()

    def test_message_labels_system_atr_targets_separately_from_provider_targets(self):
        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                row = db.execute(
                    "SELECT * FROM signals WHERE signal_id='signal-1'"
                ).fetchone()
                message = notifier._message(
                    row, 70, "immediate", None,
                    {
                        "available": True,
                        "method": "H1 ATR(14)",
                        "atr": 2.0,
                        "reference_price": 100.0,
                        "observed_at": "2026-12-06T09:45:00+00:00",
                        "targets": [103.0, 105.0],
                    },
                )
                self.assertNotIn("Расчёт системы по H1 ATR(14)", message)
                self.assertNotIn("TP1 (1,5 ATR) 103.0", message)
                self.assertNotIn("TP2 (2,5 ATR) 105.0", message)
                self.assertNotIn("это не цена входа", message)
                self.assertIn("Сейчас: 100.0", message)
                self.assertIn("TP: —", message)
            finally:
                db.close()

    def test_message_reports_unavailable_finam_quote_without_failing(self):
        class FakeFinam:
            def resolve_symbol(self, instrument):
                return "SVZ6@RTSX"

            def latest_quote(self, instrument):
                raise TimeoutError("quote timeout")

        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                row = db.execute(
                    "SELECT * FROM signals WHERE signal_id='signal-1'"
                ).fetchone()
                message = notifier._message(row, 55, "digest", FakeFinam())
                self.assertNotIn("недоступна", message)
                self.assertNotIn("нет корректной цены входа", message)
                self.assertNotIn("⚠️", message)
            finally:
                db.close()

    def test_send_adds_copy_text_button_for_verified_finam_ticker(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"ok": true, "result": {}}'

        with patch.dict(os.environ, {
            "TRADING_TELEGRAM_BOT_TOKEN": "test-token",
            "TRADING_TELEGRAM_CHAT_ID": "-100123",
        }):
            with patch.object(notifier.urllib.request, "urlopen",
                               return_value=FakeResponse()) as urlopen:
                message = "Signal\nFinam: MXZ6"
                notifier._send(message, notifier._finam_copy_codes(message))
                request = urlopen.call_args.args[0]
                payload = json.loads(request.data.decode("utf-8"))
                button = payload["reply_markup"]["inline_keyboard"][0][0]
                self.assertEqual(button["text"], "📋 MXZ6")
                self.assertEqual(button["copy_text"]["text"], "MXZ6")

    def test_legacy_telegram_secrets_are_not_used_as_fallback(self):
        with patch.dict(os.environ, {
            "TELEGRAM_BOT_TOKEN": "other-bot-token",
            "TELEGRAM_CHAT_ID": "-100999",
        }, clear=True):
            with self.assertRaisesRegex(RuntimeError, "TRADING_TELEGRAM"):
                notifier._send("must not be routed to the legacy bot")

    def test_unverified_instrument_has_no_copy_button_code(self):
        self.assertEqual(notifier._finam_copy_codes("Signal\nИсточник: feed"), [])

    def test_message_omits_finam_code_when_catalog_cannot_resolve_instrument(self):
        class FakeFinam:
            def resolve_symbol(self, instrument):
                raise LookupError("not found")

        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                row = db.execute(
                    "SELECT * FROM signals WHERE signal_id='signal-1'"
                ).fetchone()
                message = notifier._message(row, 70, "immediate", FakeFinam())
                self.assertNotIn("Поиск в Финаме:", message)
                self.assertIn("Finam: не найден", message)
                self.assertNotIn("⚠️", message)
            finally:
                db.close()

    def test_identical_source_event_is_queued_only_once_across_signal_ids(self):
        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                original = db.execute(
                    "SELECT * FROM signals WHERE signal_id='signal-1'"
                ).fetchone()
                values = dict(original)
                values["signal_id"] = "signal-duplicate-id"
                values["raw_text"] = "SBER LONG signal copied with different formatting"
                from signal_hub.provider_identity import content_fingerprint
                values["content_fingerprint"] = content_fingerprint(values["raw_text"])
                columns = list(values)
                db.execute(
                    "INSERT INTO signals (" + ",".join(columns) + ") VALUES (" +
                    ",".join("?" for _ in columns) + ")",
                    [values[column] for column in columns],
                )
                # The duplicate-ID record needs its own corroboration observation:
                # the independent feed was recorded against the original canonical ID.
                db.execute(
                    """INSERT INTO signal_observations
                       (canonical_signal_id,source,source_url,first_seen_at,last_seen_at,
                        seen_count,provider_id,content_fingerprint)
                       VALUES(?,?,?,?,?,1,?,?)""",
                    (
                        "signal-duplicate-id",
                        "feed-b",
                        "https://example.test/b",
                        values["collected_at"],
                        values["collected_at"],
                        "feed-b:platform",
                        content_fingerprint("SBER LONG signal independently described by feed-b"),
                    ),
                )
                db.commit()

                diagnostics = {}
                changed = notifier._evaluate_pending(db, set(), None, diagnostics)
                self.assertEqual(diagnostics["feed-a"]["evaluated"], 2)
                self.assertEqual(diagnostics["feed-a"]["digest"], 2)
                self.assertIn("H1 confirmation unavailable", diagnostics["feed-a"]["reasons"])
                queued = db.execute(
                    "SELECT COUNT(*) FROM telegram_notification_state"
                ).fetchone()[0]
                fingerprints = db.execute(
                    "SELECT COUNT(*) FROM telegram_notification_fingerprints"
                ).fetchone()[0]
                self.assertEqual(changed, 1)
                self.assertEqual(queued, 1)
                self.assertEqual(fingerprints, 1)
                self.assertEqual(diagnostics["feed-a"]["fingerprint_duplicates"], 1)
                self.assertEqual(
                    diagnostics["feed-a"]["fingerprint_duplicate_status"]["queued"], 1
                )
            finally:
                db.close()

    def test_archived_fingerprint_is_recovered_and_queued_for_digest(self):
        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                original = db.execute(
                    "SELECT * FROM signals WHERE signal_id='signal-1'"
                ).fetchone()
                fingerprint = notifier._notification_fingerprint(original)
                now = datetime.now(timezone.utc).isoformat()
                db.execute("""
                    INSERT INTO telegram_notification_fingerprints
                    (fingerprint,signal_id,created_at) VALUES(?,?,?)
                """, (fingerprint, "signal-1", now))
                db.execute("""
                    INSERT INTO telegram_notification_state
                    (signal_id,decision,score,status,message,updated_at)
                    VALUES(?,?,?,?,?,?)
                """, ("signal-1", "archive", 40, "archived", "", now))
                db.commit()

                diagnostics = {}
                changed = notifier._evaluate_pending(db, set(), None, diagnostics)
                row = db.execute("""
                    SELECT decision,score,status FROM telegram_notification_state
                    WHERE signal_id='signal-1'
                """).fetchone()
                self.assertEqual(changed, 1)
                self.assertEqual(tuple(row), ("digest", 50, "queued"))
                self.assertEqual(diagnostics["feed-a"]["fingerprint_recovered"], 1)
                with patch.object(notifier, "_send") as send:
                    self.assertEqual(notifier._dispatch_digest(db), 1)
                    send.assert_called_once()
            finally:
                db.close()

    def test_digest_is_queued_then_sent_once(self):
        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                changed = notifier._evaluate_pending(db, set(), None)
                self.assertEqual(changed, 1)
                self.assertEqual(
                    notifier._notification_queue_diagnostics(db),
                    {"digest": {"queued": 1}},
                )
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

    def test_forward_sent_stock_signal_to_manual_worker_with_secret_header(self):
        class FakeResponse:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return b'{"ok": true, "delivered": true}'

        signal_id = "a1b2c3d4e5f607182930"
        now = datetime.now(timezone.utc).isoformat()
        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                db.execute("""
                    INSERT INTO signals
                    (signal_id,source,source_url,published_at,collected_at,instrument,
                     direction,horizon,timeframe,entry_text,entry_price,stop_price,
                     target_prices,raw_text,completeness,parse_notes)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (signal_id,"telegram-signals-moex","https://t.me/s/demo",now,now,
                      "SBER@MISX","LONG","short","H1","от 300",300.0,294.0,
                      "[310.0]","SBER LONG","complete","[]"))
                db.execute("""
                    INSERT INTO telegram_notification_state
                    (signal_id,decision,score,status,message,updated_at,sent_at)
                    VALUES(?,?,?,?,?,?,?)
                """, (signal_id,"immediate",75,"sent","signal",now,now))
                db.commit()
                class FakeFinam:
                    def resolve_symbol(self, instrument):
                        return instrument
                with patch.dict(os.environ, {
                    "FINAM_WORKER_SIGNAL_URL": "https://worker.example/ingest/external-signal",
                    "FINAM_WORKER_SIGNAL_SECRET": "test-secret",
                }):
                    with patch.object(notifier.urllib.request, "urlopen",
                                      return_value=FakeResponse()) as urlopen:
                        result = notifier._forward_worker_pending(db, FakeFinam())
                self.assertEqual(result["forwarded"], 1)
                request = urlopen.call_args.args[0]
                self.assertEqual(request.get_header("X-signal-ingest-secret"), "test-secret")
                payload = json.loads(request.data.decode("utf-8"))
                self.assertEqual(payload["instrument"], "SBER@MISX")
                self.assertEqual(payload["direction"], "LONG")
                status = db.execute(
                    "SELECT status FROM finam_worker_delivery_state WHERE signal_id=?",
                    (signal_id,),
                ).fetchone()[0]
                self.assertEqual(status, "delivered")
            finally:
                db.close()

    def test_forward_forts_future_and_fallback_missing_publication_time(self):
        class FakeResponse:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return b'{"ok": true, "delivered": true}'

        signal_id = "fedcba9876543210abcd"
        collected = datetime.now(timezone.utc).isoformat()
        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                db.execute("""
                    INSERT INTO signals
                    (signal_id,source,source_url,published_at,collected_at,instrument,
                     direction,horizon,timeframe,entry_text,entry_price,stop_price,
                     target_prices,raw_text,completeness,parse_notes)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (signal_id,"telegram-futures","https://t.me/s/futures",None,collected,
                      "SI-6.26@FORTS","SHORT","short","H1",None,95000.0,None,
                      "[]","SI-6.26 SHORT","incomplete","[]"))
                db.execute("""
                    INSERT INTO telegram_notification_state
                    (signal_id,decision,score,status,message,updated_at,sent_at)
                    VALUES(?,?,?,?,?,?,?)
                """, (signal_id,"immediate",70,"sent","signal",collected,collected))
                db.commit()
                with patch.dict(os.environ, {
                    "FINAM_WORKER_SIGNAL_URL": "https://worker.example/ingest/external-signal",
                    "FINAM_WORKER_SIGNAL_SECRET": "test-secret",
                }):
                    class FakeFinam:
                        def resolve_symbol(self, instrument):
                            return instrument
                    with patch.object(notifier.urllib.request, "urlopen",
                                      return_value=FakeResponse()) as urlopen:
                        result = notifier._forward_worker_pending(db, FakeFinam())
                self.assertEqual(result["forwarded"], 1)
                payload = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
                self.assertEqual(payload["instrument"], "SI-6.26@FORTS")
                self.assertEqual(payload["direction"], "SHORT")
                self.assertEqual(payload["published_at"], collected)
            finally:
                db.close()

    def test_unresolved_finam_instrument_is_published_but_not_forwarded_to_worker(self):
        class FakeFinam:
            def resolve_symbol(self, instrument):
                raise LookupError("not found")

        signal_id = "unresolved-finam-001"
        now = datetime.now(timezone.utc).isoformat()
        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                db.execute("""
                    INSERT INTO signals
                    (signal_id,source,source_url,published_at,collected_at,instrument,
                     direction,horizon,timeframe,entry_text,entry_price,stop_price,
                     target_prices,raw_text,completeness,parse_notes)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (signal_id,"feed-a","https://example.test/unresolved",now,now,
                      "UNKNOWNFUT@RTSX","LONG","short","H1",None,None,None,
                      "[]","UNKNOWNFUT LONG","incomplete","[]"))
                db.execute("""
                    INSERT INTO telegram_notification_state
                    (signal_id,decision,score,status,message,updated_at,sent_at)
                    VALUES(?,?,?,?,?,?,?)
                """, (signal_id,"digest",50,"sent","signal",now,now))
                db.commit()
                with patch.dict(os.environ, {
                    "FINAM_WORKER_SIGNAL_URL": "https://worker.example/ingest/external-signal",
                    "FINAM_WORKER_SIGNAL_SECRET": "test-secret",
                }):
                    with patch.object(notifier.urllib.request, "urlopen") as urlopen:
                        result = notifier._forward_worker_pending(db, FakeFinam())
                self.assertEqual(result["forwarded"], 0)
                self.assertEqual(result["skipped_unresolved"], 1)
                urlopen.assert_not_called()
            finally:
                db.close()

    def test_worker_handoff_is_skipped_when_secret_is_not_configured(self):
        with patch.dict(os.environ, {
            "FINAM_WORKER_SIGNAL_URL": "https://worker.example/ingest/external-signal",
            "FINAM_WORKER_SIGNAL_SECRET": "",
        }):
            with patch.object(notifier, "DB_PATH", self.db_path):
                db = notifier._connect()
                try:
                    result = notifier._forward_worker_pending(db)
                    self.assertEqual(result["skipped_unconfigured"], 1)
                finally:
                    db.close()

    def test_futures_verification_fails_closed_without_finam_secret(self):
        with patch.dict(os.environ, {"FINAM_API_SECRET": ""}):
            self.assertEqual(notifier._finam_context(), (None, set()))

    def test_telegram_credentials_and_chat_are_validated_without_sending(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"ok": true, "result": {}}'

        with patch.dict(os.environ, {
            "TRADING_TELEGRAM_BOT_TOKEN": "test-token",
            "TRADING_TELEGRAM_CHAT_ID": "-100123",
        }):
            with patch.object(notifier.urllib.request, "urlopen",
                               side_effect=[FakeResponse(), FakeResponse()]) as urlopen:
                notifier._validate_telegram()
                self.assertEqual(urlopen.call_count, 2)

    def test_technical_confirmation_is_cached_for_both_directions(self):
        class FakeFinam:
            def __init__(self):
                self.calls = 0

            def historical_bars(self, instrument, timeframe, start, end):
                self.calls += 1
                interval = timedelta(hours=1) if timeframe == "TIME_FRAME_H1" else timedelta(days=1)
                return [
                    {
                        "timestamp": (end - interval * (80 - index)).isoformat(),
                        "open": 99.9 + index,
                        "high": 100.5 + index,
                        "low": 99.8 + index,
                        "close": 100.0 + index,
                        "is_data_snapshot": False,
                    }
                    for index in range(80)
                ]

        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            client = FakeFinam()
            try:
                long_result = notifier._technical_for(db, client, "SBER@MISX", "LONG")
                short_result = notifier._technical_for(db, client, "SBER@MISX", "SHORT")
                self.assertEqual(long_result, (True, True))
                self.assertEqual(short_result, (False, False))
                self.assertEqual(client.calls, 2)
            finally:
                db.close()


    def test_technical_cache_stores_atr_targets_from_fresh_finam_quote(self):
        class FakeFinam:
            def historical_bars(self, instrument, timeframe, start, end):
                interval = timedelta(hours=1) if timeframe == "TIME_FRAME_H1" else timedelta(days=1)
                return [
                    {
                        "timestamp": (end - interval * (80 - index)).isoformat(),
                        "open": 99.9 + index,
                        "high": 100.5 + index,
                        "low": 99.8 + index,
                        "close": 100.0 + index,
                        "is_data_snapshot": False,
                    }
                    for index in range(80)
                ]

            def latest_quote(self, instrument):
                return {
                    "price": 180.0,
                    "observed_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
                }

        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                notifier._technical_for(db, FakeFinam(), "SBER@MISX", "LONG")
                targets = notifier._cached_system_targets(db, "SBER@MISX", "LONG")
                self.assertIsNotNone(targets)
                self.assertTrue(targets["available"])
                self.assertEqual(targets["reference_price"], 180.0)
                self.assertEqual(len(targets["targets"]), 2)
                self.assertGreater(targets["targets"][0], 180.0)
                self.assertGreater(targets["targets"][1], targets["targets"][0])
            finally:
                db.close()

    def test_finam_refresh_budget_caches_repeated_instrument_and_reports_deferred_work(self):
        class FakeFinam:
            def resolve_symbol(self, instrument):
                return instrument

            def historical_bars(self, instrument, timeframe, start, end):
                interval = timedelta(hours=1) if timeframe == "TIME_FRAME_H1" else timedelta(days=1)
                return [
                    {
                        "timestamp": (end - interval * (80 - index)).isoformat(),
                        "open": 99.9 + index,
                        "high": 100.5 + index,
                        "low": 99.8 + index,
                        "close": 100.0 + index,
                        "is_data_snapshot": False,
                    }
                    for index in range(80)
                ]

        with patch.object(notifier, "DB_PATH", self.db_path):
            db = notifier._connect()
            try:
                original = db.execute(
                    "SELECT * FROM signals WHERE signal_id='signal-1'"
                ).fetchone()
                values = dict(original)
                values.update({
                    "signal_id": "signal-gazp",
                    "source": "feed-c",
                    "source_url": "https://example.test/gazp",
                    "instrument": "GAZP@MISX",
                    "published_at": (
                        datetime.fromisoformat(original["published_at"])
                        - timedelta(minutes=1)
                    ).isoformat(),
                    "raw_text": "GAZP LONG signal",
                })
                columns = list(values)
                db.execute(
                    "INSERT INTO signals (" + ",".join(columns) + ") VALUES (" +
                    ",".join("?" for _ in columns) + ")",
                    [values[column] for column in columns],
                )
                db.commit()

                diagnostics = {}
                with patch.object(notifier, "MAX_TECHNICAL_REFRESHES_PER_RUN", 1):
                    notifier._evaluate_pending(db, set(), FakeFinam(), diagnostics)

                technical = diagnostics["_technical_cache"]
                self.assertEqual(technical["max_refreshes_per_run"], 1)
                self.assertEqual(technical["finam_refreshes"], 1)
                self.assertEqual(technical["deferred_by_refresh_budget"], 1)
                self.assertEqual(technical["finam_unavailable"], 0)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()