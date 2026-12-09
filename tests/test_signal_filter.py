import unittest
from datetime import datetime, timezone

from signal_hub.signal_filter import evaluate_signal, is_secondary_review_candidate


class BalancedTelegramFilterTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
        self.signal = {
            "instrument": "SBER@MISX",
            "direction": "LONG",
            "published_at": "2026-12-05T08:00:00+00:00",
        }

    def test_strong_confirmed_signal_is_immediate(self):
        result = evaluate_signal(
            self.signal, now=self.now, source_closed_trades=25,
            source_win_rate_pct=60, h1_confirmed=True,
            trend_confirmed=True, independent_sources=2,
        )
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["decision"], "immediate")

    def test_missing_evidence_is_not_invented_and_goes_to_digest(self):
        result = evaluate_signal(self.signal, now=self.now)
        self.assertEqual(result["score"], 35)
        self.assertEqual(result["decision"], "archive")
        self.assertIn("H1 confirmation unavailable", result["reasons"])

    def test_options_are_excluded_from_main_channel(self):
        result = evaluate_signal(self.signal, now=self.now, is_option=True)
        self.assertFalse(result["eligible"])
        self.assertEqual(result["decision"], "excluded")

    def test_unknown_instrument_and_direction_are_rejected(self):
        result = evaluate_signal(
            {**self.signal, "instrument": None, "direction": "BUY CALL"},
            now=self.now,
        )
        self.assertEqual(result["decision"], "rejected")

    def test_stale_and_future_signals_are_rejected(self):
        stale = evaluate_signal(
            {**self.signal, "published_at": "2026-12-01T08:00:00+00:00"},
            now=self.now,
        )
        future = evaluate_signal(
            {**self.signal, "published_at": "2026-12-06T08:00:00+00:00"},
            now=self.now,
        )
        self.assertEqual(stale["decision"], "rejected")
        self.assertEqual(future["decision"], "rejected")

    def test_unresolved_rtsx_rusx_futures_are_published_without_technical_points(self):
        for instrument in ("RIZ6@RTSX", "SOMEFUT@RUSX"):
            with self.subTest(instrument=instrument):
                result = evaluate_signal(
                    {**self.signal, "instrument": instrument}, now=self.now,
                )
                self.assertTrue(result["eligible"])
                self.assertEqual(result["decision"], "archive")
                self.assertEqual(result["score"], 35)
                self.assertTrue(any("Finam не подтвердил контракт" in x
                                    for x in result["reasons"]))

    def test_forts_suffix_is_published_but_unresolved_contract_is_not_verified(self):
        result = evaluate_signal(
            {**self.signal, "instrument": "RIZ6@FORTS"}, now=self.now,
        )
        self.assertTrue(result["eligible"])
        self.assertEqual(result["decision"], "archive")
        self.assertTrue(any("Finam не подтвердил контракт" in x
                            for x in result["reasons"]))

    def test_unknown_market_suffix_is_still_rejected(self):
        result = evaluate_signal(
            {**self.signal, "instrument": "XYZ@UNKNOWN"}, now=self.now,
        )
        self.assertEqual(result["decision"], "rejected")

    def test_secondary_review_uses_each_signals_own_age(self):
        fresh = {"decision": "digest", "score": 55, "signal_age_hours": 3.1}
        stale = {"decision": "digest", "score": 60, "signal_age_hours": 18.0}
        boundary = {"decision": "digest", "score": 55, "signal_age_hours": 12.0}
        missing_age = {"decision": "digest", "score": 60}

        self.assertTrue(is_secondary_review_candidate(fresh))
        self.assertFalse(is_secondary_review_candidate(stale))
        self.assertTrue(is_secondary_review_candidate(boundary))
        self.assertFalse(is_secondary_review_candidate(missing_age))

    def test_fresh_stock_at_50_enters_secondary_review_but_future_needs_55(self):
        stock = {"instrument": "SBER@MISX", "decision": "digest",
                 "score": 50, "signal_age_hours": 10.7}
        future = {**stock, "instrument": "SRZ6@RTSX"}
        self.assertTrue(is_secondary_review_candidate(stock))
        self.assertFalse(is_secondary_review_candidate(future))

    def test_source_history_requires_at_least_twenty_closed_trades(self):
        result = evaluate_signal(
            self.signal, now=self.now, source_closed_trades=19,
            source_win_rate_pct=90,
        )
        self.assertNotIn("source history: at least 55% wins over 20+ closed trades",
                         result["reasons"])
