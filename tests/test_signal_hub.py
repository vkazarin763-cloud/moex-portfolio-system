import tempfile
import unittest

import requests
from pathlib import Path

from signal_hub.ledger import Ledger
from signal_hub.parser import parse_signal


class SignalParserTests(unittest.TestCase):
    def test_incomplete_ideas_are_preserved(self):
        item = parse_signal("telegram", "https://t.me/example/1", "SBER LONG")
        self.assertEqual(item.direction, "LONG")
        self.assertEqual(item.instrument, "SBER@MISX")
        self.assertEqual(item.completeness, "incomplete")

    def test_ordinary_uppercase_words_are_not_tickers(self):
        item = parse_signal("telegram", "https://t.me/example/2",
                            "BEST LONG signal MIX ALL market")
        self.assertIsNone(item.instrument)
        self.assertEqual(item.direction, "LONG")
        self.assertEqual(item.completeness, "incomplete")

    def test_indicator_names_are_not_tickers(self):
        for word in ("EMA", "RSI", "MACD", "ATR", "ADX", "OBV", "FOR", "MMK"):
            item = parse_signal("telegram", "https://t.me/example/indicator",
                                f"{word} LONG signal")
            self.assertIsNone(item.instrument, word)

    def test_explicit_ticker_notation_is_preserved(self):
        self.assertEqual(parse_signal("x", "u", "$SBER LONG").instrument, "SBER@MISX")
        self.assertIsNone(parse_signal("x", "u", "тикер: ABCD LONG").instrument)
        self.assertEqual(parse_signal("x", "u", "SBER@MISX LONG").instrument, "SBER@MISX")

    def test_tradingview_uppercase_words_do_not_become_tickers(self):
        for raw in ("$AI LONG", "#MOSCOW LONG", "$STOCK LONG",
                    "#THINK LONG", "$SILVER LONG", "$GAS LONG"):
            with self.subTest(raw=raw):
                self.assertIsNone(parse_signal("tradingview", "u", raw).instrument)

    def test_dated_moex_futures_contracts_are_recognized(self):
        item = parse_signal("telegram", "https://t.me/futures/1", "Si-3.26 LONG интрадей")
        self.assertEqual(item.instrument, "SI-3.26@FORTS")
        self.assertEqual(item.direction, "LONG")
        self.assertEqual(item.horizon, "intraday")
        self.assertTrue(any("MOEX futures contract" in note for note in item.parse_notes))

    def test_exchange_month_code_futures_symbols_are_recognized(self):
        item = parse_signal("telegram", "u", "#BRZ6 LONG интрадей")
        self.assertEqual(item.instrument, "BRZ6@FORTS")
        self.assertEqual(item.direction, "LONG")
        gazprom = parse_signal("telegram", "u", "#GZZ6 SHORT среднесрок")
        self.assertEqual(gazprom.instrument, "GZZ6@FORTS")

    def test_iquant_futures_contract_codes_are_recognized(self):
        cases = {
            "#NGX6 LONG интрадей": "NGX6@FORTS",
            "#CRZ6 SHORT интрадей": "CRZ6@FORTS",
            "#RIZ6 LONG среднесрок": "RIZ6@FORTS",
            "#MNZ6 SHORT среднесрок": "MNZ6@FORTS",
            "#SVZ6 LONG интрадей": "SVZ6@FORTS",
            "#PTZ6 SHORT интрадей": "PTZ6@FORTS",
            "#CCX6 LONG интрадей": "CCX6@FORTS",
            "#SRZ6 SHORT интрадей": "SRZ6@FORTS",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_signal("telegram", "u", raw).instrument, expected)

    def test_invalid_futures_expiry_is_not_accepted(self):
        item = parse_signal("telegram", "u", "BR-13.26 SHORT")
        self.assertIsNone(item.instrument)

    def test_common_issuer_aliases_are_normalized(self):
        self.assertEqual(parse_signal("x", "u", "ALROSA LONG").instrument, "ALRS@MISX")
        self.assertEqual(parse_signal("x", "u", "$LUKOIL LONG").instrument, "LKOH@MISX")
        self.assertEqual(parse_signal("x", "u", "SBRF SHORT").instrument, "SBER@MISX")

    def test_russian_issuer_names_are_recognized_conservatively(self):
        cases = {
            "Сбербанк LONG": "SBER@MISX",
            "Газпром SHORT": "GAZP@MISX",
            "Лукойл LONG": "LKOH@MISX",
            "Норникель SHORT": "GMKN@MISX",
            "Яндекс LONG": "YDEX@MISX",
            "Ростелеком SHORT": "RTKM@MISX",
            "Московская биржа LONG": "MOEX@MISX",
            "Совкомбанк SHORT": "SVCB@MISX",
            "Т-Технологии LONG": "T@MISX",
            "Мать и дитя LONG": "MDMG@MISX",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_signal("telegram", "u", raw).instrument, expected)

    def test_multiple_issuer_names_are_not_guessed(self):
        item = parse_signal("telegram", "u", "Сбербанк и Газпром LONG")
        self.assertIsNone(item.instrument)
        self.assertTrue(any("Multiple MOEX issuer names" in note for note in item.parse_notes))

    def test_intraday_short_medium_long_horizons(self):
        self.assertEqual(parse_signal("x", "u", "GAZP SHORT интрадей").horizon, "intraday")
        self.assertEqual(parse_signal("x", "u", "LKOH LONG среднесрок").horizon, "medium")
        self.assertEqual(parse_signal("x", "u", "SBER LONG долгосрок").horizon, "long")

    def test_signal_fingerprint_ignores_telegram_view_and_reaction_counters(self):
        first = parse_signal("telegram-a", "https://t.me/a/1",
            "SBER LONG интрадей 👍 4 120 views 10:00",
            published_at="2026-12-04T10:00:00+00:00")
        second = parse_signal("telegram-b", "https://t.me/b/9",
            "SBER LONG интрадей 👍 9 245 views 10:00",
            published_at="2026-12-04T10:00:05+00:00")
        self.assertEqual(first.signal_id, second.signal_id)

    def test_repeated_same_signal_after_ten_minutes_gets_new_id(self):
        first = parse_signal("telegram", "u", "SBER LONG интрадей",
                             "2026-12-04T10:00:00+00:00")
        later = parse_signal("telegram", "u", "SBER LONG интрадей",
                             "2026-12-04T10:20:00+00:00")
        self.assertNotEqual(first.signal_id, later.signal_id)

    def test_same_post_from_two_providers_has_same_id(self):
        a = parse_signal("telegram-a", "https://t.me/a/1", "SBER LONG интрадей", "2026-12-04T10:00:00+00:00")
        b = parse_signal("telegram-b", "https://t.me/b/9", "SBER LONG интрадей", "2026-12-04T10:00:05+00:00")
        self.assertEqual(a.signal_id, b.signal_id)


class VirtualLedgerTests(unittest.TestCase):
    def test_recollected_signal_restores_instrument_after_quarantine(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            raw = "#SVZ6 LONG интрадей"
            old_parse = parse_signal("telegram", "u", raw,
                                     published_at="2026-12-04T10:00:00+00:00")
            old_data = old_parse.to_dict()
            old_data["instrument"] = None
            old_data["parse_notes"] = ["Excluded from Finam virtual tracking: old MIC"]
            ledger.save_signal(old_data)

            reparsed = parse_signal("telegram", "u", raw,
                                    published_at="2026-12-04T10:00:00+00:00")
            self.assertEqual(reparsed.instrument, "SVZ6@FORTS")
            ledger.save_signal(reparsed.to_dict())

            row = ledger.db.execute(
                "SELECT instrument,direction,horizon FROM signals WHERE signal_id=?",
                (old_parse.signal_id,),
            ).fetchone()
            self.assertEqual(row, ("SVZ6@FORTS", "LONG", "intraday"))
            self.assertEqual(ledger.report()["signals_total"], 1)
            ledger.close()

    def test_cross_provider_duplicate_is_not_inserted_against_legacy_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            first = parse_signal("telegram-a", "https://t.me/a/1", "SBER LONG интрадей",
                                 published_at="2026-12-04T10:00:00+00:00").to_dict()
            first["signal_id"] = "legacy-source-url-hash"
            ledger.save_signal(first)
            second = parse_signal("telegram-b", "https://t.me/b/9", "SBER LONG интрадей",
                                  published_at="2026-12-04T10:00:05+00:00").to_dict()
            ledger.save_signal(second)
            self.assertEqual(ledger.report()["signals_total"], 1)
            ledger.close()

    def test_virtual_trade_does_not_close_on_entry_quote_or_stale_levels(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u",
                "$SBER LONG вход 250 стоп 260 цель 240 интрадей",
                published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(signal.signal_id,
                "2026-12-04T10:05:00+00:00", 250, "test"))
            # Same timestamp cannot trigger; both supplied levels are on the
            # wrong side of the actual entry and must be ignored thereafter.
            self.assertEqual(ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T10:05:00+00:00", 250),
                {"stop_loss": 0, "take_profit": 0, "partial_take_profit": 0})
            self.assertEqual(ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T11:00:00+00:00", 239),
                {"stop_loss": 0, "take_profit": 0, "partial_take_profit": 0})
            status = ledger.db.execute(
                "SELECT status FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,)).fetchone()[0]
            self.assertEqual(status, "open")
            ledger.close()

    def test_virtual_trade_ignores_level_already_crossed_at_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u",
                "$SBER LONG вход 250 стоп 240 цель 270 интрадей",
                published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(signal.signal_id,
                "2026-12-04T10:05:00+00:00", 280, "test"))
            self.assertEqual(ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T11:00:00+00:00", 290),
                {"stop_loss": 0, "take_profit": 0, "partial_take_profit": 0})
            status = ledger.db.execute(
                "SELECT status FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,)).fetchone()[0]
            self.assertEqual(status, "open")
            ledger.close()

    def test_long_virtual_trade_closes_at_stop_loss(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u",
                "$SBER LONG вход 250 стоп 240 цель 270 интрадей",
                published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(signal.signal_id,
                "2026-12-04T10:05:00+00:00", 250, "test"))
            exits = ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T11:00:00+00:00", 239)
            row = ledger.db.execute(
                "SELECT status,exit_price,exit_reason,gross_return_pct FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,)).fetchone()
            self.assertEqual(exits, {"stop_loss": 1, "take_profit": 0, "partial_take_profit": 0})
            self.assertEqual(row[:3], ("closed", 239.0, "stop_loss"))
            self.assertAlmostEqual(row[3], -4.4)
            self.assertEqual(ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T12:00:00+00:00", 230),
                {"stop_loss": 0, "take_profit": 0, "partial_take_profit": 0})
            ledger.close()

    def test_short_virtual_trade_closes_at_take_profit(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u",
                "$SBER SHORT вход 250 стоп 260 цель 230 интрадей",
                published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(signal.signal_id,
                "2026-12-04T10:05:00+00:00", 250, "test"))
            exits = ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T11:00:00+00:00", 229)
            row = ledger.db.execute(
                "SELECT status,exit_price,exit_reason,gross_return_pct FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,)).fetchone()
            self.assertEqual(exits, {"stop_loss": 0, "take_profit": 1, "partial_take_profit": 0})
            self.assertEqual(row[:3], ("closed", 229.0, "take_profit"))
            self.assertAlmostEqual(row[3], 8.4)
            ledger.close()

    def test_two_targets_realize_half_at_tp1_and_rest_at_tp2(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal(
                "telegram", "u",
                "$SBER LONG вход 250 стоп 240 цель 1: 265 цель 2: 275 интрадей",
                published_at="2026-12-04T10:00:00+00:00",
            )
            ledger.save_signal(signal.to_dict())
            self.assertEqual(signal.target_prices, [265.0, 275.0])
            self.assertTrue(ledger.open_virtual_trade(
                signal.signal_id, "2026-12-04T10:05:00+00:00", 250, "test"
            ))
            first = ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T11:00:00+00:00", 266
            )
            self.assertEqual(first, {
                "stop_loss": 0, "take_profit": 0, "partial_take_profit": 1
            })
            row = ledger.db.execute(
                """SELECT status,gross_return_pct,remaining_fraction,
                          realized_return_pct,tp1_hit
                   FROM virtual_trades WHERE signal_id=?""",
                (signal.signal_id,),
            ).fetchone()
            self.assertEqual(row[0], "open")
            self.assertAlmostEqual(row[1], 6.4)
            self.assertAlmostEqual(row[2], 0.5)
            self.assertAlmostEqual(row[3], 3.2)
            self.assertEqual(row[4], 1)
            second = ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T12:00:00+00:00", 276
            )
            self.assertEqual(second, {
                "stop_loss": 0, "take_profit": 1, "partial_take_profit": 0
            })
            closed = ledger.db.execute(
                "SELECT status,gross_return_pct,remaining_fraction,exit_reason "
                "FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,),
            ).fetchone()
            self.assertEqual(closed[0], "closed")
            self.assertAlmostEqual(closed[1], 8.4)
            self.assertEqual(closed[2], 0.0)
            self.assertEqual(closed[3], "take_profit_2")
            ledger.close()

    def test_short_two_targets_realize_half_at_tp1_and_rest_at_tp2(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal(
                "telegram", "u",
                "$SBER SHORT вход 250 стоп 260 цель 1: 235 цель 2: 225 интрадей",
                published_at="2026-12-04T10:00:00+00:00",
            )
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(
                signal.signal_id, "2026-12-04T10:05:00+00:00", 250, "test"
            ))
            first = ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T11:00:00+00:00", 234
            )
            self.assertEqual(first, {
                "stop_loss": 0, "take_profit": 0, "partial_take_profit": 1
            })
            second = ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T12:00:00+00:00", 224
            )
            self.assertEqual(second, {
                "stop_loss": 0, "take_profit": 1, "partial_take_profit": 0
            })
            row = ledger.db.execute(
                "SELECT status,gross_return_pct FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,),
            ).fetchone()
            self.assertEqual(row[0], "closed")
            self.assertAlmostEqual(row[1], 8.4)
            ledger.close()

    def test_stop_after_tp1_keeps_realized_half_profit(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal(
                "telegram", "u",
                "$SBER LONG вход 250 стоп 240 цель 1: 265 цель 2: 275 интрадей",
                published_at="2026-12-04T10:00:00+00:00",
            )
            ledger.save_signal(signal.to_dict())
            ledger.open_virtual_trade(
                signal.signal_id, "2026-12-04T10:05:00+00:00", 250, "test"
            )
            ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T11:00:00+00:00", 266
            )
            result = ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T12:00:00+00:00", 239
            )
            self.assertEqual(result, {
                "stop_loss": 1, "take_profit": 0, "partial_take_profit": 0
            })
            row = ledger.db.execute(
                "SELECT status,gross_return_pct FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,),
            ).fetchone()
            self.assertEqual(row[0], "closed")
            self.assertAlmostEqual(row[1], 1.0)
            ledger.close()

    def test_system_targets_are_used_when_provider_has_no_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal(
                "telegram", "u", "$SBER LONG вход 250 стоп 240 интрадей",
                published_at="2026-12-04T10:00:00+00:00",
            )
            ledger.save_signal(signal.to_dict())
            ledger.db.execute(
                "UPDATE signals SET system_target_prices='[265.0,275.0]' WHERE signal_id=?",
                (signal.signal_id,),
            )
            ledger.db.commit()
            ledger.open_virtual_trade(
                signal.signal_id, "2026-12-04T10:05:00+00:00", 250, "test"
            )
            result = ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T11:00:00+00:00", 266
            )
            self.assertEqual(result, {
                "stop_loss": 0, "take_profit": 0, "partial_take_profit": 1
            })
            ledger.close()

    def test_missing_stop_and_target_leave_virtual_trade_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u", "$SBER LONG интрадей",
                                  published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(signal.signal_id,
                "2026-12-04T10:05:00+00:00", 250, "test"))
            self.assertEqual(ledger.close_trades_on_levels(
                "SBER@MISX", "2026-12-04T11:00:00+00:00", 300),
                {"stop_loss": 0, "take_profit": 0, "partial_take_profit": 0})
            status = ledger.db.execute(
                "SELECT status FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,)).fetchone()[0]
            self.assertEqual(status, "open")
            ledger.close()

    def test_legacy_duplicate_signals_are_quarantined_without_deleting_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            first = parse_signal("telegram-a", "u",
                "SBER LONG интрадей 👍 2 100 views",
                "2026-12-04T10:00:00+00:00").to_dict()
            second = parse_signal("telegram-b", "v",
                "SBER LONG интрадей 👍 9 250 views",
                "2026-12-04T10:03:00+00:00").to_dict()
            second["signal_id"] = "legacy-duplicate-id"
            # Simulate records already persisted before the fingerprint fix.
            ledger.save_signal(first)
            fields = ["signal_id","source","source_url","author","published_at","collected_at",
                      "instrument","direction","horizon","timeframe","entry_text","entry_price",
                      "stop_price","target_prices","raw_text","completeness","parse_notes"]
            values = [second.get(k) for k in fields]
            import json
            values[13] = json.dumps(values[13] or [])
            values[16] = json.dumps(values[16] or [])
            ledger.db.execute(
                "INSERT INTO signals (" + ",".join(fields) + ") VALUES (" +
                ",".join("?" for _ in fields) + ")", values)
            ledger.db.commit()
            self.assertTrue(ledger.open_virtual_trade(first["signal_id"],
                "2026-12-04T10:05:00+00:00", 250, "test"))
            # Simulate a second trade that was already persisted before the
            # same-direction stacking guard was introduced.
            ledger.db.execute(
                """INSERT INTO virtual_trades
                   (signal_id,instrument,direction,horizon,opened_at,entry_price,
                    latest_at,latest_price,gross_return_pct)
                   VALUES(?,?,?,?,?,?,?,?,0)""",
                (second["signal_id"], second["instrument"], second["direction"],
                 second["horizon"], "2026-12-04T10:06:00+00:00", 251,
                 "2026-12-04T10:06:00+00:00", 251),
            )
            ledger.db.commit()

            result = ledger.deduplicate_existing_signals()
            self.assertEqual(result["duplicate_signals_quarantined"], 1)
            self.assertEqual(result["duplicate_virtual_trades_quarantined"], 1)
            statuses = dict(ledger.db.execute(
                "SELECT signal_id,status FROM virtual_trades").fetchall())
            self.assertEqual(statuses[first["signal_id"]], "open")
            self.assertEqual(statuses[second["signal_id"]], "duplicate")
            self.assertEqual(ledger.report()["virtual_trades_open"], 1)
            self.assertEqual(ledger.db.execute(
                "SELECT COUNT(*) FROM virtual_trades WHERE status='duplicate'").fetchone()[0], 1)
            ledger.close()

    def test_statistics_reset_archives_old_trades_without_reopening_old_signals(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            old = parse_signal("telegram", "u", "$SBER LONG интрадей",
                               published_at="2026-12-03T10:00:00+00:00")
            ledger.save_signal(old.to_dict())
            self.assertTrue(ledger.open_virtual_trade(old.signal_id,
                "2026-12-03T10:05:00+00:00", 250, "test"))
            ledger.mark_to_market("SBER@MISX", "2026-12-03T11:00:00+00:00", 255, "test")
            old_pending = parse_signal("telegram", "u", "$LKOH SHORT интрадей",
                                       published_at="2026-12-03T12:00:00+00:00")
            ledger.save_signal(old_pending.to_dict())

            reset = ledger.archive_virtual_statistics()
            self.assertEqual(reset["archived_virtual_trades"], 1)
            self.assertGreater(reset["cleared_price_observations"], 0)
            report = ledger.report()
            self.assertEqual(report["virtual_trades_total"], 0)
            self.assertEqual(report["virtual_trades_open"], 0)
            self.assertEqual(report["virtual_trades_archived"], 1)
            self.assertEqual(report["signals_total"], 2)
            self.assertEqual(ledger.pending_virtual_signals(), [])
            self.assertFalse(ledger.open_virtual_trade(old_pending.signal_id,
                "2026-12-04T10:05:00+00:00", 100, "test"))

            fresh = parse_signal("telegram", "u", "$GAZP SHORT интрадей",
                                 published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(fresh.to_dict())
            self.assertEqual(
                [item["signal_id"] for item in ledger.pending_virtual_signals()],
                [fresh.signal_id],
            )
            ledger.close()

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
            self.assertFalse(ledger.open_virtual_trade(signal.signal_id,
                "2026-12-04T10:02:00+00:00", 252, "test"))
            ledger.mark_to_market("SBER@MISX", "2026-12-04T11:00:00+00:00", 253, "test")
            report = ledger.report()
            self.assertEqual(report["virtual_trades_total"], 1)
            ledger.close()


    def test_source_author_ranking_uses_closed_trades_and_separates_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            cases = [
                ("https://example.com/1", "SBER LONG интрадей", 100.0, 104.0),
                ("https://example.com/2", "SBER SHORT интрадей", 100.0, 102.0),
                ("https://example.com/3", "SBER LONG среднесрок", 100.0, None),
            ]
            for index, (url, raw, entry, exit_price) in enumerate(cases):
                signal = parse_signal("test-source", url, raw,
                    published_at=f"2026-12-04T10:0{index}:00+00:00", author="Test Author")
                ledger.save_signal(signal.to_dict())
                opened_at = f"2026-12-04T10:1{index}:00+00:00"
                self.assertTrue(ledger.open_virtual_trade(
                    signal.signal_id, opened_at, entry, "test"))
                if exit_price is not None:
                    self.assertTrue(ledger.close_virtual_trade(
                        signal.signal_id, f"2026-12-04T11:1{index}:00+00:00",
                        exit_price, "test"))
                else:
                    ledger.mark_to_market("SBER@MISX",
                        "2026-12-04T12:00:00+00:00", 103.0, "test")
            report = ledger.source_performance_report()
            self.assertEqual(len(report["ranked_sources_authors"]), 1)
            item = report["ranked_sources_authors"][0]
            self.assertEqual(item["source"], "test-source")
            self.assertEqual(item["author"], "Test Author")
            self.assertEqual(item["closed_trades"], 2)
            self.assertEqual(item["open_trades"], 1)
            self.assertEqual(item["wins"], 1)
            self.assertEqual(item["losses"], 1)
            self.assertEqual(item["win_rate_pct"], 50.0)
            self.assertEqual(item["avg_closed_return_pct"], 1.0)
            self.assertEqual(item["avg_open_return_pct"], 3.0)
            self.assertEqual(len(report["ranked_sources"]), 1)
            self.assertEqual(report["ranked_sources"][0]["source"], "test-source")
            self.assertEqual(report["ranked_authors"][0]["author"], "Test Author")
            self.assertEqual(report["ranked_sources"][0]["closed_trades"], 2)
            self.assertIsNone(report["ranked_sources"][0]["rank"])
            self.assertEqual(report["ranked_sources"][0]["sample_status"], "preliminary")
            self.assertIn("at least 5", report["minimum_sample_warning"])
            self.assertEqual(report["performance_by_direction"][0]["direction"], "LONG")
            self.assertEqual(report["performance_by_instrument"][0]["instrument"], "SBER@MISX")
            self.assertEqual(len(report["performance_by_horizon"]), 2)
            ledger.close()


class FakeFinam:
    def __init__(self, quote):
        self.quote = quote

    def latest_quote(self, symbol):
        return {**self.quote, "instrument": symbol}



    def test_invalid_open_legacy_trade_is_archived_but_excluded_from_performance(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u", "$FAKE LONG интрадей",
                                  published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(signal.signal_id,
                "2026-12-04T10:05:00+00:00", 10.0, "test"))
            self.assertEqual(ledger.invalidate_open_trades_for_instrument(
                "FAKE@MISX", "not present in active directory"), 1)
            row = ledger.db.execute(
                "SELECT status,exit_reason FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,)).fetchone()
            self.assertEqual(row[0], "invalid")
            self.assertIn("Invalid instrument", row[1])
            report = ledger.report()
            self.assertEqual(report["virtual_trades_total"], 0)
            self.assertEqual(report["virtual_trades_invalid"], 1)
            self.assertEqual(report["virtual_trades_open"], 0)
            ledger.close()

class AlwaysOpenTradingCalendar:
    def is_open_at(self, timestamp, market):
        return True


class ClosedTradingCalendar:
    def is_open_at(self, timestamp, market):
        return False


class FinamSyncTests(unittest.TestCase):
    def test_quote_before_publication_does_not_open_trade(self):
        from signal_hub.finam_sync import sync_finam_prices
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u", "SBER LONG среднесрок",
                                  published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            fake = FakeFinam({"price": 250.0, "observed_at": "2026-12-04T09:59:00+00:00",
                              "source": "Finam Trade API"})
            result = sync_finam_prices(ledger, fake, AlwaysOpenTradingCalendar())
            self.assertEqual(result["opened_virtual_trades"], 0)
            self.assertEqual(ledger.report()["virtual_trades_total"], 0)
            ledger.close()

    def test_quote_outside_moex_session_does_not_open_trade(self):
        from datetime import datetime
        from signal_hub.finam_sync import sync_finam_prices
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u", "SBER LONG среднесрок",
                                  published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            fake = FakeFinam({"price": 250.0, "observed_at": "2026-12-04T10:05:00+00:00",
                              "source": "Finam Trade API"})
            result = sync_finam_prices(
                ledger, fake, ClosedTradingCalendar(),
                now=datetime.fromisoformat("2026-12-04T10:05:30+00:00"),
            )
            self.assertEqual(result["opened_virtual_trades"], 0)
            self.assertEqual(result["skipped_outside_session"], 1)
            self.assertEqual(ledger.report()["virtual_trades_total"], 0)
            ledger.close()

    def test_post_publication_fresh_quote_opens_during_current_session(self):
        from datetime import datetime, timezone
        from signal_hub.finam_sync import sync_finam_prices
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u", "SBER SHORT среднесрок",
                                  published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            fake = FakeFinam({"price": 250.0, "observed_at": "2026-12-04T10:05:00+00:00",
                              "source": "Finam Trade API"})
            result = sync_finam_prices(
                ledger, fake, AlwaysOpenTradingCalendar(),
                now=datetime.fromisoformat("2026-12-04T10:05:30+00:00"),
            )
            self.assertEqual(result["opened_virtual_trades"], 1)
            self.assertEqual(ledger.report()["virtual_trades_total"], 1)
            ledger.close()

    def test_friday_quote_does_not_backdate_entry_when_sync_runs_on_saturday(self):
        from datetime import datetime
        from signal_hub.finam_sync import sync_finam_prices

        class FridayOnlyCalendar:
            def is_open_at(self, timestamp, market):
                return str(timestamp).startswith("2026-12-04")

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u", "SBER LONG среднесрок",
                                  published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            fake = FakeFinam({"price": 250.0, "observed_at": "2026-12-04T20:49:00+00:00",
                              "source": "Finam Trade API"})
            result = sync_finam_prices(
                ledger, fake, FridayOnlyCalendar(),
                now=datetime.fromisoformat("2026-12-05T04:00:00+00:00"),
            )
            self.assertEqual(result["opened_virtual_trades"], 0)
            self.assertEqual(result["skipped_outside_session"], 1)
            self.assertEqual(ledger.report()["virtual_trades_total"], 0)
            ledger.close()

    def test_stale_quote_is_rejected_even_if_calendar_reports_open(self):
        from datetime import datetime
        from signal_hub.finam_sync import sync_finam_prices
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u", "SBER LONG среднесрок",
                                  published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            fake = FakeFinam({"price": 250.0, "observed_at": "2026-12-04T10:00:00+00:00",
                              "source": "Finam Trade API"})
            result = sync_finam_prices(
                ledger, fake, AlwaysOpenTradingCalendar(),
                now=datetime.fromisoformat("2026-12-04T10:10:00+00:00"),
            )
            self.assertEqual(result["opened_virtual_trades"], 0)
            self.assertEqual(result["skipped_stale_quotes"], 1)
            self.assertEqual(ledger.report()["virtual_trades_total"], 0)
            ledger.close()


    def test_stale_live_quote_uses_fresh_closed_m1_bar_for_mark_only(self):
        from datetime import datetime
        from signal_hub.finam_sync import sync_finam_prices

        class FakeFinamWithM1(FakeFinam):
            def historical_bars(self, symbol, timeframe, start_time, end_time):
                self.requested_timeframe = timeframe
                return [{
                    "timestamp": "2026-12-04T10:08:00+00:00",
                    "close": {"value": "260.0"},
                    "volume": {"value": "12"},
                    "is_data_snapshot": False,
                }]

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal(
                "telegram", "u", "SBER LONG интрадей",
                published_at="2026-12-04T09:59:00+00:00",
            )
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(
                signal.signal_id, "2026-12-04T10:01:00+00:00", 250.0, "test",
            ))
            fake = FakeFinamWithM1({
                "price": 251.0,
                "observed_at": "2026-12-04T10:00:00+00:00",
                "source": "Finam Trade API",
            })
            result = sync_finam_prices(
                ledger, fake, AlwaysOpenTradingCalendar(),
                now=datetime.fromisoformat("2026-12-04T10:10:00+00:00"),
            )
            row = ledger.db.execute(
                "SELECT latest_price,latest_at,status FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,),
            ).fetchone()
            self.assertEqual(fake.requested_timeframe, "TIME_FRAME_M1")
            self.assertEqual(result["updated_open_trades"], 1)
            self.assertEqual(result["updated_open_trades_from_m1_bars"], 1)
            self.assertEqual(row[0], 260.0)
            self.assertEqual(row[1], "2026-12-04T10:09:00+00:00")
            self.assertEqual(row[2], "open")
            self.assertEqual(result["closed_by_stop_loss"], 0)
            self.assertEqual(result["closed_by_take_profit"], 0)
            ledger.close()

    def test_stale_or_snapshot_m1_bar_does_not_update_open_trade(self):
        from datetime import datetime
        from signal_hub.finam_sync import sync_finam_prices

        class FakeFinamWithM1(FakeFinam):
            def historical_bars(self, symbol, timeframe, start_time, end_time):
                return [{
                    "timestamp": "2026-12-04T10:08:00+00:00",
                    "close": {"value": "260.0"},
                    "volume": {"value": "12"},
                    "is_data_snapshot": True,
                }]

        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal(
                "telegram", "u", "SBER LONG интрадей",
                published_at="2026-12-04T09:59:00+00:00",
            )
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(
                signal.signal_id, "2026-12-04T10:01:00+00:00", 250.0, "test",
            ))
            fake = FakeFinamWithM1({
                "price": 251.0,
                "observed_at": "2026-12-04T10:00:00+00:00",
                "source": "Finam Trade API",
            })
            result = sync_finam_prices(
                ledger, fake, AlwaysOpenTradingCalendar(),
                now=datetime.fromisoformat("2026-12-04T10:10:00+00:00"),
            )
            row = ledger.db.execute(
                "SELECT latest_price,status FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,),
            ).fetchone()
            self.assertEqual(result["updated_open_trades"], 0)
            self.assertEqual(result["skipped_stale_quote_updates"], 1)
            self.assertEqual(row[0], 250.0)
            self.assertEqual(row[1], "open")
            ledger.close()



class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeFinamSession:
    def __init__(self):
        self.get_calls = []

    def post(self, url, json, timeout):
        return FakeResponse({"token": "test-token"})

    def get(self, url, headers, timeout):
        self.get_calls.append(url)
        if url.endswith("/v1/assets"):
            return FakeResponse({"assets": [
                {"symbol": "SBER@MISX", "ticker": "SBER", "mic": "MISX", "is_archived": False},
                {"symbol": "LKOH@MISX", "ticker": "LKOH", "mic": "MISX", "is_archived": False},
                {"symbol": "ALRS@MISX", "ticker": "ALRS", "mic": "MISX", "is_archived": False},
                {"symbol": "ALL@XASX", "ticker": "ALL", "mic": "XASX", "is_archived": False},
                {"symbol": "OLD@MISX", "ticker": "OLD", "mic": "MISX", "is_archived": True},
            ]})
        if url.endswith("/SBER@MISX/quotes/latest"):
            return FakeResponse({"quote": {
                "last": {"value": "250.5"}, "timestamp": "2026-12-04T10:05:00Z"
            }})
        raise AssertionError(f"Unexpected Finam URL: {url}")


class MoexTradingCalendarTests(unittest.TestCase):
    def test_weekly_timetable_and_daily_exceptions(self):
        from signal_hub.market_hours import MoexTradingCalendar

        class CalendarSession:
            def __init__(self):
                self.calls = 0

            def get(self, url, params, timeout):
                self.calls += 1
                return FakeResponse({
                    "timetable": {
                        "columns": ["week_day", "is_work_day", "start_time", "stop_time"],
                        "data": [
                            [1, 1, "07:00:00", "23:50:00"],
                            [2, 1, "07:00:00", "23:50:00"],
                            [3, 1, "07:00:00", "23:50:00"],
                            [4, 1, "07:00:00", "23:50:00"],
                            [5, 1, "07:00:00", "23:50:00"],
                            [6, 1, "10:00:00", "19:00:00"],
                            [7, 0, None, None],
                        ],
                    },
                    "dailytable": {
                        "columns": ["date", "is_work_day", "start_time", "stop_time"],
                        "data": [
                            ["2026-12-05", 1, "10:00:00", "19:00:00"],
                            ["2026-12-06", 0, None, None],
                            ["2026-12-07", 1, "08:00:00", "18:00:00"],
                        ],
                    },
                })

        session = CalendarSession()
        calendar = MoexTradingCalendar(session=session)
        self.assertFalse(calendar.is_open_at("2026-12-04T03:59:00Z", "stock"))
        self.assertTrue(calendar.is_open_at("2026-12-04T04:00:00Z", "stock"))
        self.assertTrue(calendar.is_open_at("2026-12-04T20:49:00Z", "futures"))
        self.assertFalse(calendar.is_open_at("2026-12-04T20:50:00Z", "futures"))
        self.assertFalse(calendar.is_open_at("2026-12-05T06:59:00Z", "stock"))
        self.assertTrue(calendar.is_open_at("2026-12-05T07:00:00Z", "stock"))
        self.assertFalse(calendar.is_open_at("2026-12-05T19:00:00Z", "futures"))
        self.assertFalse(calendar.is_open_at("2026-12-06T08:00:00Z", "futures"))
        self.assertTrue(calendar.is_open_at("2026-12-07T05:00:00Z", "stock"))
        self.assertFalse(calendar.is_open_at("2026-12-07T16:00:00Z", "stock"))
        self.assertEqual(session.calls, 2)

    def test_calendar_failure_is_not_treated_as_open(self):
        from signal_hub.market_hours import MoexTradingCalendar

        class BrokenSession:
            def get(self, url, params, timeout):
                raise RuntimeError("calendar unavailable")

        calendar = MoexTradingCalendar(session=BrokenSession())
        with self.assertRaises(RuntimeError):
            calendar.is_open_at("2026-12-04T10:05:00Z", "stock")


class FinamInstrumentResolutionTests(unittest.TestCase):
    def test_resolves_ticker_from_finam_active_asset_directory(self):
        from signal_hub.finam_marketdata import FinamMarketData
        session = FakeFinamSession()
        client = FinamMarketData(secret="test-secret", session=session)
        quote = client.latest_quote("SBER@MISX")
        self.assertEqual(quote["instrument"], "SBER@MISX")
        self.assertEqual(quote["price"], 250.5)
        self.assertEqual(sum(url.endswith("/v1/assets") for url in session.get_calls), 1)

    def test_unknown_or_archived_ticker_is_rejected_before_quote_request(self):
        from signal_hub.finam_marketdata import FinamMarketData
        session = FakeFinamSession()
        client = FinamMarketData(secret="test-secret", session=session)
        with self.assertRaises(LookupError):
            client.latest_quote("FAKE@MISX")
        with self.assertRaises(LookupError):
            client.latest_quote("OLD@MISX")
        self.assertEqual(len(session.get_calls), 1)
        self.assertTrue(session.get_calls[0].endswith("/v1/assets"))


class FailingAssetsFinamSession(FakeFinamSession):
    def get(self, url, headers, timeout):
        self.get_calls.append(url)
        if url.endswith("/v1/assets"):
            response = requests.Response()
            response.status_code = 500
            raise requests.HTTPError("500 Server Error", response=response)
        if "/v1/assets/all?" in url:
            return FakeResponse({"assets": [
                {"symbol": "SBER@MISX", "ticker": "SBER", "mic": "MISX", "is_archived": False}
            ], "next_cursor": ""})
        if url.endswith("/SBER@MISX/quotes/latest"):
            return FakeResponse({"quote": {
                "last": {"value": "250.5"}, "timestamp": "2026-12-04T10:05:00Z"
            }})
        raise AssertionError(f"Unexpected Finam URL: {url}")


class FinamDerivativeSymbolNormalizationTests(unittest.TestCase):
    def test_bare_finam_derivative_symbol_is_qualified_with_mic(self):
        from signal_hub.finam_marketdata import FinamMarketData

        class DerivativesSession(FakeFinamSession):
            def get(self, url, headers, timeout):
                self.get_calls.append(url)
                if url.endswith("/v1/assets"):
                    return FakeResponse({"assets": [
                        {"symbol": "SVZ6", "ticker": "SVZ6", "mic": "RTSX",
                         "type": "FUTURES", "is_archived": False},
                        {"symbol": "BRF7", "ticker": "BRF7", "mic": "RTSX",
                         "name": "BR-1.27", "type": "FUTURES", "is_archived": False},
                        {"symbol": "SVZ6", "ticker": "SVZ6", "mic": "RTSX",
                         "name": "SILV-12.26", "type": "FUTURES", "is_archived": False},
                    ]})
                raise AssertionError(f"Unexpected Finam URL: {url}")

        client = FinamMarketData(secret="test-secret", session=DerivativesSession())
        self.assertEqual(client.resolve_symbol("SVZ6@FORTS"), "SVZ6@RTSX")
        self.assertEqual(client.resolve_symbol("BRF7@FORTS"), "BRF7@RTSX")
        self.assertEqual(client.resolve_symbol("BR-1.27@FORTS"), "BRF7@RTSX")
        self.assertEqual(client.resolve_symbol("SILV-12.26@FORTS"), "SVZ6@RTSX")


class FinamAssetsFallbackTests(unittest.TestCase):
    def test_uses_paginated_all_assets_when_assets_endpoint_returns_500(self):
        from signal_hub.finam_marketdata import FinamMarketData
        session = FailingAssetsFinamSession()
        client = FinamMarketData(secret="test-secret", session=session)
        quote = client.latest_quote("SBER")
        self.assertEqual(quote["instrument"], "SBER@MISX")
        self.assertEqual(quote["price"], 250.5)
        self.assertTrue(any("/v1/assets/all?cursor=0&only_active=true" in url
                            for url in session.get_calls))


class FinamMarketAliasTests(unittest.TestCase):
    def test_issuer_aliases_resolve_to_moex_tickers(self):
        from signal_hub.finam_marketdata import FinamMarketData
        client = FinamMarketData(secret="test-secret", session=FakeFinamSession())
        self.assertEqual(client.resolve_symbol("ALROSA@MISX"), "ALRS@MISX")
        self.assertEqual(client.resolve_symbol("LUKOIL@MISX"), "LKOH@MISX")
        self.assertEqual(client.resolve_symbol("SBRF@MISX"), "SBER@MISX")

    def test_explicit_mic_never_falls_back_to_another_exchange(self):
        from signal_hub.finam_marketdata import FinamMarketData
        client = FinamMarketData(secret="test-secret", session=FakeFinamSession())
        with self.assertRaises(LookupError):
            client.resolve_symbol("ALL@MISX")


class ValidatingFakeFinam(FakeFinam):
    def resolve_symbol(self, symbol):
        if symbol == "SBER@MISX":
            return symbol
        raise LookupError(f"{symbol} is not an active MOEX instrument")


class PendingInstrumentCleanupTests(unittest.TestCase):
    def test_invalid_legacy_ticker_is_quarantined_but_signal_is_kept(self):
        from datetime import datetime
        from signal_hub.finam_sync import sync_finam_prices
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u", "$FAKE LONG интрадей",
                                  published_at="2026-12-04T10:00:00+00:00")
            # Simulate a bad ticker written by an older parser version.
            signal.instrument = "FAKE@MISX"
            ledger.save_signal(signal.to_dict())
            fake = ValidatingFakeFinam({"price": 1.0, "observed_at": "2026-12-04T10:05:00+00:00",
                                        "source": "Finam Trade API"})
            result = sync_finam_prices(
                ledger, fake, AlwaysOpenTradingCalendar(),
                now=datetime.fromisoformat("2026-12-04T10:05:30+00:00"),
            )
            row = ledger.db.execute("SELECT instrument,raw_text,parse_notes FROM signals WHERE signal_id=?",
                                    (signal.signal_id,)).fetchone()
            self.assertEqual(result["rejected_pending_instruments"], 1)
            self.assertIsNone(row[0])
            self.assertEqual(row[1], "$FAKE LONG интрадей")
            self.assertIn("Excluded from Finam virtual tracking", row[2])
            self.assertEqual(ledger.report()["virtual_trades_total"], 0)
            ledger.close()


if __name__ == "__main__":
    unittest.main()


class FinamOptionsChainTests(unittest.TestCase):
    def test_options_chain_uses_finams_contract_symbols_and_strikes(self):
        from signal_hub.finam_marketdata import FinamMarketData

        class OptionsSession(FakeFinamSession):
            def get(self, url, headers, timeout, params=None):
                self.get_calls.append(url)
                if url.endswith("/v1/assets"):
                    return FakeResponse({"assets": [
                        {"symbol": "SBER@MISX", "ticker": "SBER", "mic": "MISX",
                         "is_archived": False}
                    ]})
                if url.endswith("/SBER@MISX/options"):
                    self.params = params
                    return FakeResponse({"symbol": "SBER@MISX", "options": [
                        {"symbol": "SBER-12.26-300-C@FORTS", "type": "CALL",
                         "strike": {"value": "300"},
                         "expiration_last_day": {"year": 2026, "month": 12, "day": 18}},
                        {"symbol": "SBER-12.26-300-P@FORTS", "type": "PUT",
                         "strike": {"value": "300"},
                         "expiration_last_day": {"year": 2026, "month": 12, "day": 18}}
                    ]})
                raise AssertionError(f"Unexpected Finam URL: {url}")

        session = OptionsSession()
        client = FinamMarketData(secret="test-secret", session=session)
        chain = client.options_chain("SBER@MISX", expiration_date={"year": 2026, "month": 12})
        self.assertEqual(len(chain), 2)
        self.assertEqual(chain[0]["symbol"], "SBER-12.26-300-C@FORTS")
        self.assertEqual(chain[1]["type"], "PUT")
        self.assertEqual(chain[0]["underlying_symbol"], "SBER@MISX")
        self.assertEqual(session.params, {"expiration_date.year": 2026, "expiration_date.month": 12})

    def test_options_chain_rejects_unknown_underlying_before_request(self):
        from signal_hub.finam_marketdata import FinamMarketData
        session = FakeFinamSession()
        client = FinamMarketData(secret="test-secret", session=session)
        with self.assertRaises(LookupError):
            client.options_chain("UNKNOWN@MISX")
        self.assertEqual(len(session.get_calls), 1)


class OptionIdeaParsingTests(unittest.TestCase):
    def test_parses_explicit_call_buy_with_expiry_and_strike(self):
        from signal_hub.options import parse_option_idea
        idea = parse_option_idea("SBER BUY CALL strike 300 expiry 2026-12-18")
        self.assertEqual(idea["underlying_symbol"], "SBER@MISX")
        self.assertEqual(idea["option_type"], "CALL")
        self.assertEqual(idea["action"], "BUY")
        self.assertEqual(idea["strike"], 300.0)
        self.assertEqual(idea["expiration_date"], "2026-12-18")

    def test_parses_put_sell_and_dmy_expiry(self):
        from signal_hub.options import parse_option_idea
        idea = parse_option_idea("GAZP SELL PUT 150 18.12.2026")
        self.assertEqual(idea["option_type"], "PUT")
        self.assertEqual(idea["action"], "SELL")
        self.assertEqual(idea["expiration_date"], "2026-12-18")

    def test_ambiguous_or_incomplete_option_text_is_not_tracked(self):
        from signal_hub.options import parse_option_idea
        self.assertIsNone(parse_option_idea("SBER CALL 300"))
        self.assertIsNone(parse_option_idea("SBER BUY CALL PUT 300 2026-12-18"))
        self.assertIsNone(parse_option_idea("SBER CALL 300 2026-12-18"))

    def test_resolves_only_exact_finam_chain_contract(self):
        from signal_hub.options import resolve_option_contract
        idea = {"option_type": "CALL", "strike": 300.0,
                "expiration_date": "2026-12-18"}
        chain = [
            {"symbol": "SBER-12.26-300-C@RTSX", "type": "CALL",
             "strike": {"value": "300"},
             "expiration_last_day": {"year": 2026, "month": 12, "day": 18}},
            {"symbol": "SBER-12.26-300-P@RTSX", "type": "PUT",
             "strike": {"value": "300"},
             "expiration_last_day": {"year": 2026, "month": 12, "day": 18}},
        ]
        resolved = resolve_option_contract(chain, idea)
        self.assertEqual(resolved["symbol"], "SBER-12.26-300-C@RTSX")
        self.assertIsNone(resolve_option_contract(chain[1:], idea))

    def test_option_ideas_are_saved_separately_from_underlying_trades(self):
        from signal_hub.options import parse_option_idea
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "options.sqlite")
            signal = parse_signal("telegram", "u",
                "SBER BUY CALL strike 300 expiry 2026-12-18",
                published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            ledger.save_option_idea(signal.signal_id, parse_option_idea(signal.raw_text))
            row = ledger.db.execute(
                "SELECT underlying_symbol,option_type,strike,expiration_date,action,option_symbol,resolution_status FROM option_ideas"
            ).fetchone()
            self.assertEqual(row, ("SBER@MISX", "CALL", 300.0, "2026-12-18",
                                   "BUY", None, "unresolved"))
            self.assertEqual(ledger.report()["virtual_trades_total"], 0)
            ledger.close()


class OptionSourceCoverageTests(unittest.TestCase):
    def test_official_moex_public_channel_is_in_options_sources(self):
        from signal_hub.sources import PUBLIC_SOURCES
        self.assertIn("telegram-options", PUBLIC_SOURCES)
        self.assertIn("https://t.me/s/MoscowExchangeOfficial",
                      PUBLIC_SOURCES["telegram-options"])


class OptionPremiumLedgerTests(unittest.TestCase):
    def _seed(self, ledger, action="BUY"):
        from signal_hub.options import parse_option_idea
        raw = f"SBER {action} CALL strike 300 expiry 2026-12-18"
        signal = parse_signal("telegram", "u", raw,
                              published_at="2026-12-04T10:00:00+00:00")
        ledger.save_signal(signal.to_dict())
        ledger.save_option_idea(signal.signal_id, parse_option_idea(raw))
        ledger.resolve_option_idea(signal.signal_id, "SBER-12.26-300-C@RTSX")
        return signal.signal_id

    def test_buy_option_return_uses_premium_not_underlying(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "options.sqlite")
            sid = self._seed(ledger, "BUY")
            self.assertTrue(ledger.open_option_virtual_trade(
                sid, "2026-12-04T10:05:00+00:00", 10.0, "Finam"))
            self.assertEqual(ledger.mark_option_to_market(
                "SBER-12.26-300-C@RTSX", "2026-12-04T11:00:00+00:00", 12.0), 1)
            row = ledger.db.execute(
                "SELECT entry_premium,latest_premium,gross_return_pct FROM option_virtual_trades WHERE signal_id=?",
                (sid,)).fetchone()
            self.assertEqual(row[:2], (10.0, 12.0))
            self.assertAlmostEqual(row[2], 20.0)
            ledger.close()

    def test_sell_option_return_is_inverse_of_premium_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "options.sqlite")
            sid = self._seed(ledger, "SELL")
            self.assertTrue(ledger.open_option_virtual_trade(
                sid, "2026-12-04T10:05:00+00:00", 10.0, "Finam"))
            ledger.mark_option_to_market(
                "SBER-12.26-300-C@RTSX", "2026-12-04T11:00:00+00:00", 12.0)
            row = ledger.db.execute(
                "SELECT gross_return_pct FROM option_virtual_trades WHERE signal_id=?",
                (sid,)).fetchone()
            self.assertAlmostEqual(row[0], -20.0)
            ledger.close()

    def test_option_trade_cannot_open_before_signal_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "options.sqlite")
            sid = self._seed(ledger)
            self.assertFalse(ledger.open_option_virtual_trade(
                sid, "2026-12-04T09:59:00+00:00", 10.0, "Finam"))
            ledger.close()


class OptionFinamSyncTests(unittest.TestCase):
    def test_sync_resolves_exact_contract_and_opens_on_premium_quote(self):
        from datetime import datetime
        from signal_hub.options import parse_option_idea
        from signal_hub.finam_sync import sync_finam_prices
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "options.sqlite")
            raw = "SBER BUY CALL strike 300 expiry 2026-12-18"
            signal = parse_signal("telegram", "u", raw,
                                  published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            ledger.save_option_idea(signal.signal_id, parse_option_idea(raw))

            class FakeOptionsFinam:
                def options_chain(self, underlying_symbol, expiration_date=None, root=None):
                    return [{"symbol": "SBER-12.26-300-C@RTSX", "type": "CALL",
                             "strike": {"value": "300"},
                             "expiration_last_day": {"year": 2026, "month": 12, "day": 18}}]
                def latest_quote(self, symbol):
                    return {"instrument": symbol, "price": 11.5,
                            "observed_at": "2026-12-04T10:05:00+00:00",
                            "source": "Finam option premium"}

            result = sync_finam_prices(
                ledger, FakeOptionsFinam(), AlwaysOpenTradingCalendar(),
                now=datetime.fromisoformat("2026-12-04T10:05:30+00:00"),
            )
            self.assertEqual(result["option_contracts_resolved"], 1)
            self.assertEqual(result["opened_option_trades"], 1)
            row = ledger.db.execute(
                "SELECT option_symbol,entry_premium FROM option_virtual_trades WHERE signal_id=?",
                (signal.signal_id,)).fetchone()
            self.assertEqual(row, ("SBER-12.26-300-C@RTSX", 11.5))
            self.assertEqual(ledger.report()["virtual_trades_total"], 0)
            self.assertEqual(ledger.option_report()["option_virtual_trades_total"], 1)
            ledger.close()


class BCSOptionStrategyCollectorTests(unittest.TestCase):
    def test_bcs_multi_leg_posts_are_archived_without_stock_signals(self):
        from unittest.mock import patch
        from signal_hub.sources import collect_bcs_option_strategies
        html = """
        <article class="post">
          <a href="/profit/post/example-id">Разбор опционной доски $SNGSP</a>
          <a class="author">ua1cec_invest</a>
          <time datetime="2026-11-24T10:51:00+03:00"></time>
          Для покупки волатильности Long: ATM стрэддл strike 40.
          Стрэнгл (Call 44 + Put 38). Для продажи волатильности Short.
          Экспирация 18.12.2026.
        </article>
        """
        class Response:
            text = html
            def raise_for_status(self):
                return None
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "bcs.sqlite")
            with patch("signal_hub.sources.requests.get", return_value=Response()):
                result = collect_bcs_option_strategies(
                    ledger, "https://bcs-express.ru/profit/tags/options"
                )
            self.assertEqual(result["strategies_saved"], 1)
            row = ledger.db.execute(
                "SELECT underlying_symbol,strategy_type,parsed_legs,parsing_status "
                "FROM option_strategy_ideas"
            ).fetchone()
            self.assertEqual(row[0], "SNGSP@MISX")
            self.assertEqual(row[1], "MOEX_STOCKS:COMMENTARY:STRADDLE")
            self.assertIn('"option_type": "CALL"', row[2])
            self.assertEqual(row[3], "review_required")
            self.assertEqual(ledger.report()["signals_total"], 0)
            self.assertEqual(ledger.report()["virtual_trades_total"], 0)
            ledger.close()

    def test_bcs_antibot_shell_is_reported_as_blocked(self):
        from unittest.mock import patch
        from signal_hub.sources import collect_bcs_option_strategies
        class Response:
            text = '<html><body><js-challenge-loader></js-challenge-loader><div id="id_captcha_frame_div"></div></body></html>'
            def raise_for_status(self):
                return None
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "bcs-blocked.sqlite")
            with patch("signal_hub.sources.requests.get", return_value=Response()):
                result = collect_bcs_option_strategies(
                    ledger, "https://bcs-express.ru/profit/tags/options"
                )
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["strategies_saved"], 0)
            ledger.close()

    def test_bcs_direct_article_body_fallback_is_archived(self):
        from unittest.mock import patch
        from signal_hub.sources import collect_bcs_option_strategies
        html = """
        <html><body><div class="content">
        Автор: trader_x. Разбор опционной доски $RUAL. До экспирации 26 дней.
        Call 24 + Put 20. Короткий стрэнгл. Экспирация 16.12.2026.
        </div></body></html>
        """
        class Response:
            text = html
            def raise_for_status(self):
                return None
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "bcs-direct.sqlite")
            with patch("signal_hub.sources.requests.get", return_value=Response()):
                result = collect_bcs_option_strategies(
                    ledger, "https://bcs-express.ru/profit/post/example"
                )
            self.assertEqual(result["strategies_saved"], 1)
            self.assertEqual(result["status"], "ok")
            row = ledger.db.execute(
                "SELECT underlying_symbol,parsed_legs FROM option_strategy_ideas"
            ).fetchone()
            self.assertEqual(row[0], "RUAL@MISX")
            self.assertIn('"CALL"', row[1])
            self.assertIn('"PUT"', row[1])
            ledger.close()


class SmartLabOptionsCollectorTests(unittest.TestCase):
    def test_smartlab_option_posts_are_archived_without_underlying_signals(self):
        from unittest.mock import patch
        from signal_hub.sources import collect_smartlab_option_ideas
        listing = """
        <html><body>
          <a href="/blog/1380136.php">Природный газ. Опционный расклад</a>
          <a href="/blog/1380045.php">ВТБ - профили улыбки</a>
          <a href="/blog/1375809.php">Опционы США, Nvidia и Cameco</a>
        </body></html>
        """
        article = """
        <html><body><div class="topic">
          <h1 class="title">Природный газ. Опционный расклад</h1>
          <ul class="action blog_more">
            <li class="date">26 ноября 2026, 10:00</li>
            <li class="author"><a>trader_x</a></li>
          </ul>
          <div class="content">
            Автор: trader_x. NGZ6. Рассматриваю CALL 3.5 и PUT 3.0,
            стратегия стрэнгл на экспирацию. Это обзор возможной конструкции,
            не готовая рекомендация BUY или SELL.
          </div>
        </div></body></html>
        """
        class Response:
            def __init__(self, text): self.text = text
            def raise_for_status(self): return None
        def fake_get(url, **kwargs):
            return Response(listing if url.endswith("/options/") else article)
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "smartlab.sqlite")
            with patch("signal_hub.sources.requests.get", side_effect=fake_get):
                result = collect_smartlab_option_ideas(
                    ledger, "https://smart-lab.ru/options/"
                )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["candidates"], 3)
            self.assertEqual(result["strategies_saved"], 3)
            rows = ledger.db.execute(
                "SELECT source,underlying_symbol,parsed_legs,parsing_status "
                "FROM option_strategy_ideas ORDER BY source_url"
            ).fetchall()
            self.assertTrue(all(row[0] == "smart-lab-options" for row in rows))
            gas = next(row for row in rows if '"CALL"' in row[2] and '"PUT"' in row[2])
            self.assertEqual(gas[3], "review_required")
            metadata = ledger.db.execute(
                "SELECT author,published_at FROM option_strategy_ideas LIMIT 1"
            ).fetchone()
            self.assertEqual(metadata[0], "trader_x")
            self.assertTrue(metadata[1].startswith("2026-11-26T10:00:00"))
            self.assertEqual(ledger.report()["signals_total"], 0)
            self.assertEqual(ledger.report()["virtual_trades_total"], 0)
            ledger.close()

    def test_smartlab_options_handles_listing_with_no_matching_posts(self):
        from unittest.mock import patch
        from signal_hub.sources import collect_smartlab_option_ideas
        class Response:
            text = "<html><body><a href='/blog/123.php'>Новости рынка</a></body></html>"
            def raise_for_status(self): return None
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "smartlab-empty.sqlite")
            with patch("signal_hub.sources.requests.get", return_value=Response()):
                result = collect_smartlab_option_ideas(
                    ledger, "https://smart-lab.ru/options/"
                )
            self.assertEqual(result["status"], "empty")
            self.assertEqual(result["strategies_saved"], 0)
            ledger.close()


class OptionStrategyClassificationTests(unittest.TestCase):
    def test_trade_diary_is_not_mistaken_for_a_new_recommendation(self):
        from signal_hub.option_strategy_parser import analyze_option_strategy
        legs = [
            {"option_type": "PUT", "strike": 155.0, "action": None, "expiration_date": None},
            {"option_type": "PUT", "strike": 155.0, "action": None, "expiration_date": None},
            {"option_type": "PUT", "strike": 144.0, "action": None, "expiration_date": None},
        ]
        result = analyze_option_strategy(
            "Опционный разбор",
            "Текущая позиция: держу путы 155 и 144. Закрыл часть, тейк-план на завтра.",
            legs,
        )
        self.assertEqual(result["content_class"], "TRADE_JOURNAL")
        self.assertEqual(result["strategy_family"], "MULTI_LEG_UNCLASSIFIED")
        self.assertEqual(len(result["legs"]), 2)
        self.assertFalse(result["is_actionable_candidate"])

    def test_educational_post_is_separated_from_trade_idea(self):
        from signal_hub.option_strategy_parser import analyze_option_strategy
        result = analyze_option_strategy(
            "Опционные виражи в калькуляторе",
            "Разбор теории: как работает календарный спред и можно ли заработать.",
            [],
        )
        self.assertEqual(result["content_class"], "EDUCATIONAL")
        self.assertEqual(result["strategy_family"], "CALENDAR_SPREAD")
        self.assertFalse(result["is_actionable_candidate"])

    def test_multi_leg_recommendation_candidate_requires_complete_legs(self):
        from signal_hub.option_strategy_parser import analyze_option_strategy
        legs = [
            {"option_type": "CALL", "strike": 44.0, "action": None, "expiration_date": None},
            {"option_type": "PUT", "strike": 38.0, "action": None, "expiration_date": None},
        ]
        result = analyze_option_strategy(
            "Идея купить волатильность",
            "Предлагаю купить стрэнгл: CALL 44 + PUT 38.",
            legs,
        )
        self.assertEqual(result["content_class"], "RECOMMENDATION_CANDIDATE")
        self.assertEqual(result["strategy_family"], "STRANGLE")
        self.assertEqual(len(result["legs"]), 2)
        self.assertFalse(result["is_actionable_candidate"])


class OptionStrategyLedgerRefreshTests(unittest.TestCase):
    def test_recollection_updates_existing_strategy_instead_of_preserving_stale_parse(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "refresh.sqlite")
            base = {
                "strategy_id": "same-post-id",
                "source": "smart-lab-options",
                "source_url": "https://smart-lab.ru/blog/123.php",
                "author": "author",
                "published_at": "2026-12-04T10:00:00+00:00",
                "underlying_symbol": None,
                "strategy_type": "COMMENTARY:UNSPECIFIED",
                "parsed_legs": [],
                "parsing_status": "review_required",
                "raw_text": "old parse",
                "collected_at": "2026-12-04T10:01:00+00:00",
            }
            ledger.save_option_strategy_idea(base)
            refreshed = dict(base)
            refreshed.update({
                "strategy_type": "TRADE_JOURNAL:MULTI_LEG_UNCLASSIFIED",
                "parsed_legs": [{"option_type": "PUT", "strike": 155.0}],
                "raw_text": "new parse",
                "collected_at": "2026-12-04T11:01:00+00:00",
            })
            ledger.save_option_strategy_idea(refreshed)
            row = ledger.db.execute(
                "SELECT strategy_type,parsed_legs,raw_text FROM option_strategy_ideas WHERE strategy_id=?",
                ("same-post-id",),
            ).fetchone()
            self.assertEqual(row[0], "TRADE_JOURNAL:MULTI_LEG_UNCLASSIFIED")
            self.assertIn('"strike": 155.0', row[1])
            self.assertEqual(row[2], "new parse")
            ledger.close()


class OptionContractExtractionTests(unittest.TestCase):
    def test_explicit_option_actions_and_expiry_are_extracted(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        legs = extract_option_legs(
            "Рекомендую BUY CALL 300 и BUY PUT 280. Экспирация 18.12.2026."
        )
        self.assertEqual(len(legs), 2)
        self.assertEqual([leg["action"] for leg in legs], ["BUY", "BUY"])
        self.assertEqual([leg["expiration_date"] for leg in legs],
                         ["2026-12-18", "2026-12-18"])

    def test_missing_action_or_expiry_stays_incomplete(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        legs = extract_option_legs("CALL 300 и PUT 280, возможная конструкция")
        self.assertEqual(len(legs), 2)
        self.assertTrue(all(leg["action"] is None for leg in legs))
        self.assertTrue(all(leg["expiration_date"] is None for leg in legs))

    def test_moex_and_foreign_underlyings_are_separated(self):
        from signal_hub.option_strategy_parser import resolve_moex_underlying
        self.assertEqual(resolve_moex_underlying("Идея по SBER")["market"], "MOEX_STOCKS")
        self.assertEqual(resolve_moex_underlying("Опционы на NGZ6")["market"], "MOEX_FORTS")
        self.assertEqual(resolve_moex_underlying("NVDA CALL 150")["market"], "NON_MOEX")
        self.assertEqual(resolve_moex_underlying("Опционный рынок без тикера")["market"], "UNKNOWN")


    def test_opposite_actions_are_assigned_to_their_own_option_legs(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        legs = extract_option_legs(
            "BUY CALL 300, SELL PUT 280. Экспирация 18.12.2026."
        )
        self.assertEqual([leg["action"] for leg in legs], ["BUY", "SELL"])


class ExpandedOptionParsingTests(unittest.TestCase):
    def test_action_inherits_across_legs_but_resets_for_opposite_action(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        inherited = extract_option_legs(
            "BUY CALL 300 + PUT 280. Экспирация 18.12.2026."
        )
        self.assertEqual([x["action"] for x in inherited], ["BUY", "BUY"])
        mixed = extract_option_legs(
            "BUY CALL 300, SELL PUT 280. Экспирация 18.12.2026."
        )
        self.assertEqual([x["action"] for x in mixed], ["BUY", "SELL"])

    def test_expiry_day_is_not_misread_as_option_strike(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        legs = extract_option_legs(
            "PUT 155 (4 DEC), PUT 144 (11 DEC), BUY CALL 300. Экспирация 18.12.2026."
        )
        self.assertEqual([x["strike"] for x in legs], [155.0, 144.0, 300.0])

    def test_action_does_not_leak_into_next_sentence(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        legs = extract_option_legs(
            "BUY CALL 300. PUT 280 рассматриваю как альтернативу."
        )
        self.assertEqual([x["action"] for x in legs], ["BUY", None])

    def test_additional_moex_stock_tickers_are_recognized(self):
        from signal_hub.option_strategy_parser import resolve_moex_underlying
        for ticker in ("IRAO", "CNRU", "TRMK", "SOFL", "EUTR", "ASTR"):
            with self.subTest(ticker=ticker):
                self.assertEqual(resolve_moex_underlying("Опцион на " + ticker)["symbol"], ticker)

    def test_futures_roots_and_russian_aliases_are_recognized(self):
        from signal_hub.option_strategy_parser import resolve_moex_underlying
        cases = {
            "NGZ6": "NGZ6",
            "SIZ6": "SIZ6",
            "RIU6": "RIU6",
            "MXZ6": "MXZ6",
            "CNYZ6": "CNYZ6",
            "СИ Z6": "SIZ6",
            "РИ U6": "RIU6",
            "МХ Z6": "MXZ6",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                result = resolve_moex_underlying("Опционная идея " + source)
                self.assertEqual(result["market"], "MOEX_FORTS")
                self.assertEqual(result["symbol"], expected)


class OptionExpiryAssociationTests(unittest.TestCase):
    def test_multiple_expiries_are_associated_with_nearest_option_leg(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        legs = extract_option_legs(
            "BUY CALL 300. Экспирация 18.12.2026. "
            "SELL PUT 280. Экспирация 25.12.2026."
        )
        self.assertEqual(len(legs), 2)
        self.assertEqual(
            [leg["expiration_date"] for leg in legs],
            ["2026-12-18", "2026-12-25"],
        )
        self.assertEqual([leg["action"] for leg in legs], ["BUY", "SELL"])

    def test_invalid_calendar_date_is_not_accepted_as_expiry(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        legs = extract_option_legs("BUY CALL 300. Экспирация 31.02.2026.")
        self.assertEqual(len(legs), 1)
        self.assertIsNone(legs[0]["expiration_date"])
        self.assertEqual(legs[0]["resolution_status"], "incomplete")

    def test_single_expiry_can_be_shared_by_explicit_multi_leg_strategy(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        legs = extract_option_legs(
            "BUY CALL 300 + SELL PUT 280. Экспирация 18.12.2026."
        )
        self.assertEqual([leg["expiration_date"] for leg in legs],
                         ["2026-12-18", "2026-12-18"])


class RealWorldOptionSpreadParsingTests(unittest.TestCase):
    def test_smartlab_bull_call_spread_with_grouped_strikes(self):
        from signal_hub.option_strategy_parser import (
            analyze_option_strategy, extract_option_legs, resolve_moex_underlying,
        )
        title = "Как продать кусок будущего. Опционы на SiZ6"
        raw = (
            "Допустим, инвестор ожидает умеренное ослабление рубля к 17 декабря. "
            "Покупаем право на рост. На скриншоте есть два опциона Call с одинаковой "
            "датой исполнения: Call 81 000 — цена покупки 2 254 рубля. "
            "Call 83 500 — цена продажи 650 рублей. "
            "Так получается Bull Call Spread."
        )
        published = "2026-12-02T12:00:00+00:00"
        legs = extract_option_legs(raw, published)
        self.assertEqual([x["strike"] for x in legs], [81000.0, 83500.0])
        self.assertEqual([x["action"] for x in legs], ["BUY", "SELL"])
        self.assertEqual([x["expiration_date"] for x in legs],
                         ["2026-12-17", "2026-12-17"])
        self.assertTrue(all(x["expiration_year_inferred"] for x in legs))
        self.assertEqual(resolve_moex_underlying(title + " " + raw)["symbol"], "SIZ6")
        analysis = analyze_option_strategy(title, raw, legs)
        self.assertEqual(analysis["strategy_family"], "VERTICAL_SPREAD")
        self.assertFalse(analysis["is_actionable_candidate"])


    def test_smartlab_article_contextual_expiry_and_named_bull_call_spread(self):
        from signal_hub.option_strategy_parser import (
            analyze_option_strategy, extract_option_legs,
        )
        title = "Как продать кусок будущего за 650 рублей. Опционы на SiZ6"
        raw = (
            "Допустим, инвестор ожидает умеренное ослабление рубля к 17 декабря. "
            "Покупаем право на рост. Call 81 000 — цена покупки 2 254 рубля. "
            "Call 83 500 — цена продажи 650 рублей. "
            "Так получается Bull Call Spread. В конце статьи упомянуты "
            "Protective Put, Covered Call, Collar, Straddle и Butterfly. "
            "Материал носит информационно-образовательный характер."
        )
        legs = extract_option_legs(raw, "2026-11-27T10:00:00+00:00")
        self.assertEqual([x["expiration_date"] for x in legs],
                         ["2026-12-17", "2026-12-17"])
        self.assertTrue(all(x["expiration_year_inferred"] for x in legs))
        self.assertEqual([x["action"] for x in legs], ["BUY", "SELL"])
        analysis = analyze_option_strategy(title, raw, legs)
        self.assertEqual(analysis["strategy_family"], "VERTICAL_SPREAD")
        self.assertEqual(analysis["content_class"], "EDUCATIONAL")
        self.assertFalse(analysis["is_actionable_candidate"])

    def test_yearless_expiry_does_not_match_month_inside_author_name(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        raw = (
            "Готовых опционных конструкций СинАппс. "
            "Инвестор ожидает умеренное ослабление рубля к 17 декабря. "
            "Call 81 000 — цена покупки. Call 83 500 — цена продажи."
        )
        legs = extract_option_legs(raw, "2026-11-27T10:00:00+00:00")
        self.assertEqual([x["expiration_date"] for x in legs],
                         ["2026-12-17", "2026-12-17"])
        self.assertTrue(all(x["expiration_year_inferred"] for x in legs))

    def test_explicit_year_expiry_is_not_marked_inferred(self):
        from signal_hub.option_strategy_parser import extract_option_legs
        legs = extract_option_legs(
            "BUY CALL 81 000. Экспирация 17.12.2026."
        )
        self.assertEqual(legs[0]["expiration_date"], "2026-12-17")
        self.assertFalse(legs[0]["expiration_year_inferred"])
        self.assertEqual(legs[0]["resolution_status"], "parsed")


class VirtualTradeAutomaticExitTests(unittest.TestCase):
    def test_opposite_signal_closes_existing_virtual_trade(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            original = parse_signal(
                "telegram", "u", "$SBER LONG интрадей",
                published_at="2026-12-04T10:00:00+00:00",
            )
            ledger.save_signal(original.to_dict())
            self.assertTrue(ledger.open_virtual_trade(
                original.signal_id, "2026-12-04T10:05:00+00:00", 250, "test"
            ))
            opposite = parse_signal(
                "telegram", "u", "$SBER SHORT интрадей",
                published_at="2026-12-04T10:30:00+00:00",
            )
            ledger.save_signal(opposite.to_dict())
            exits = ledger.close_trades_on_signal_or_timeout(
                "SBER@MISX", "2026-12-04T10:35:00+00:00", 245
            )
            row = ledger.db.execute(
                "SELECT status,exit_reason,exit_price FROM virtual_trades WHERE signal_id=?",
                (original.signal_id,),
            ).fetchone()
            self.assertEqual(exits, {"reverse_signal": 1, "time_exit": 0})
            self.assertEqual(row, ("closed", "reverse_signal", 245.0))
            ledger.close()

    def test_intraday_horizon_times_out_after_eight_hours_not_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal(
                "telegram", "u", "$SBER LONG интрадей",
                published_at="2026-12-04T10:00:00+00:00",
            )
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(
                signal.signal_id, "2026-12-04T10:05:00+00:00", 250, "test"
            ))
            early = ledger.close_trades_on_signal_or_timeout(
                "SBER@MISX", "2026-12-04T18:04:59+00:00", 255
            )
            self.assertEqual(early, {"reverse_signal": 0, "time_exit": 0})
            due = ledger.close_trades_on_signal_or_timeout(
                "SBER@MISX", "2026-12-04T18:05:00+00:00", 255
            )
            row = ledger.db.execute(
                "SELECT status,exit_reason,exit_price FROM virtual_trades WHERE signal_id=?",
                (signal.signal_id,),
            ).fetchone()
            self.assertEqual(due, {"reverse_signal": 0, "time_exit": 1})
            self.assertEqual(row, ("closed", "time_exit", 255.0))
            ledger.close()

    def test_short_horizon_times_out_after_three_days_not_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal("telegram", "u", "$SBER LONG краткосрок",
                                  published_at="2026-12-04T10:00:00+00:00")
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(
                signal.signal_id, "2026-12-04T10:05:00+00:00", 250, "test"))
            early = ledger.close_trades_on_signal_or_timeout(
                "SBER@MISX", "2026-12-07T10:04:59+00:00", 255)
            self.assertEqual(early, {"reverse_signal": 0, "time_exit": 0})
            due = ledger.close_trades_on_signal_or_timeout(
                "SBER@MISX", "2026-12-07T10:05:00+00:00", 255)
            self.assertEqual(due, {"reverse_signal": 0, "time_exit": 1})
            ledger.close()
    def test_missing_horizon_uses_twenty_four_hour_safety_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            signal = parse_signal(
                "telegram", "u", "$SBER LONG",
                published_at="2026-12-04T10:00:00+00:00",
            )
            ledger.save_signal(signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(
                signal.signal_id, "2026-12-04T10:05:00+00:00", 250, "test"
            ))
            exits = ledger.close_trades_on_signal_or_timeout(
                "SBER@MISX", "2026-12-05T10:05:00+00:00", 252
            )
            self.assertEqual(exits, {"reverse_signal": 0, "time_exit": 1})
            ledger.close()


class RepeatedVirtualEntryProtectionTests(unittest.TestCase):
    # Regression coverage for same-direction signal stacking.
    def test_new_same_direction_signal_does_not_stack_open_virtual_trade(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            first = parse_signal(
                "telegram", "u", "#SRZ6 SHORT интрадей",
                published_at="2026-12-04T10:00:00+00:00",
            )
            second = parse_signal(
                "telegram", "u", "#SRZ6 SHORT интрадей",
                published_at="2026-12-04T13:00:00+00:00",
            )
            ledger.save_signal(first.to_dict())
            ledger.save_signal(second.to_dict())
            self.assertTrue(ledger.open_virtual_trade(
                first.signal_id, "2026-12-04T10:05:00+00:00", 28500, "test"
            ))
            self.assertFalse(ledger.open_virtual_trade(
                second.signal_id, "2026-12-04T13:05:00+00:00", 28400, "test"
            ))
            self.assertIn(
                "treated as confirmation",
                ledger.paper_tracking_exclusion_reason(second.signal_id),
            )
            count = ledger.db.execute(
                "SELECT COUNT(*) FROM virtual_trades WHERE instrument=? AND status='open'",
                ("SRZ6@FORTS",),
            ).fetchone()[0]
            self.assertEqual(count, 1)
            ledger.close()

    def test_opposite_direction_signal_can_open_and_replace_old_direction(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(Path(tmp) / "test.sqlite")
            long_signal = parse_signal(
                "telegram", "u", "#SRZ6 LONG интрадей",
                published_at="2026-12-04T10:00:00+00:00",
            )
            short_signal = parse_signal(
                "telegram", "u", "#SRZ6 SHORT интрадей",
                published_at="2026-12-04T11:00:00+00:00",
            )
            ledger.save_signal(long_signal.to_dict())
            ledger.save_signal(short_signal.to_dict())
            self.assertTrue(ledger.open_virtual_trade(
                long_signal.signal_id, "2026-12-04T10:05:00+00:00", 28500, "test"
            ))
            self.assertTrue(ledger.open_virtual_trade(
                short_signal.signal_id, "2026-12-04T11:05:00+00:00", 28400, "test"
            ))
            ledger.close()


class ProviderTakeProfitParsingTests(unittest.TestCase):
    def test_numbered_tp_labels_are_parsed_as_prices_not_indices(self):
        item = parse_signal(
            "telegram", "u",
            "$SBER LONG вход 250 стоп 240 TP1: 265 TP2: 275 интрадей",
        )
        self.assertEqual(item.target_prices, [265.0, 275.0])

    def test_russian_and_english_take_profit_variants_are_parsed(self):
        cases = (
            ("SBER LONG тейк-профит 270", [270.0]),
            ("SBER LONG цель 1: 265 цель 2: 275", [265.0, 275.0]),
            ("SBER LONG take profit: 280", [280.0]),
            ("SBER LONG target 1=265 target 2=275", [265.0, 275.0]),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(
                    parse_signal("telegram", "u", raw).target_prices, expected
                )

    def test_missing_provider_targets_remain_missing_not_invented(self):
        item = parse_signal("telegram", "u", "SBER LONG стоп 240 интрадей")
        self.assertEqual(item.target_prices, [])
        self.assertTrue(any("Target not specified" in note for note in item.parse_notes))
