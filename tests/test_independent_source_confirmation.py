import tempfile
import unittest
from pathlib import Path

from signal_hub.ledger import Ledger, count_independent_sources


class IndependentSourceConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name) / "signals.sqlite")

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def add_signal(
        self, signal_id, source, published_at, *,
        horizon=None, timeframe=None, instrument="SBER@MISX", direction="LONG",
    ):
        self.ledger.db.execute(
            """
            INSERT INTO signals (
                signal_id,source,source_url,author,published_at,collected_at,
                instrument,direction,horizon,timeframe,entry_text,entry_price,
                stop_price,target_prices,raw_text,completeness,parse_notes
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                signal_id, source, f"https://example.test/{signal_id}", None,
                published_at, published_at, instrument, direction, horizon,
                timeframe, None, None, None, "[]", signal_id, "incomplete", "[]",
            ),
        )
        self.ledger.db.commit()

    def test_missing_horizon_and_timeframe_do_not_block_same_setup_match(self):
        self.add_signal(
            "a", "telegram-feed", "2026-12-06T09:00:00+00:00",
        )
        self.add_signal(
            "b", "tradingview", "2026-12-06T09:05:00+00:00",
            horizon="short", timeframe="H1",
        )

        self.assertEqual(
            count_independent_sources(self.ledger.db, "a"),
            2,
        )

    def test_conflicting_known_horizon_blocks_match(self):
        self.add_signal(
            "a", "telegram-feed", "2026-12-06T09:00:00+00:00",
            horizon="short", timeframe="H1",
        )
        self.add_signal(
            "b", "tradingview", "2026-12-06T09:05:00+00:00",
            horizon="long", timeframe="H1",
        )

        self.assertEqual(
            count_independent_sources(self.ledger.db, "a"),
            1,
        )

    def test_conflicting_known_timeframe_blocks_match(self):
        self.add_signal(
            "a", "telegram-feed", "2026-12-06T09:00:00+00:00",
            horizon="short", timeframe="H1",
        )
        self.add_signal(
            "b", "tradingview", "2026-12-06T09:05:00+00:00",
            horizon="short", timeframe="D1",
        )

        self.assertEqual(
            count_independent_sources(self.ledger.db, "a"),
            1,
        )

    def test_time_window_and_instrument_direction_must_still_match(self):
        self.add_signal(
            "a", "telegram-feed", "2026-12-06T09:00:00+00:00",
        )
        self.add_signal(
            "b", "tradingview", "2026-12-06T09:11:00+00:00",
        )
        self.add_signal(
            "c", "smart-lab", "2026-12-06T09:05:00+00:00",
            instrument="GAZP@MISX",
        )
        self.add_signal(
            "d", "another-feed", "2026-12-06T09:05:00+00:00",
            direction="SHORT",
        )

        self.assertEqual(
            count_independent_sources(self.ledger.db, "a"),
            1,
        )

    def test_multiple_pages_from_same_source_count_once(self):
        self.add_signal(
            "a", "telegram-feed", "2026-12-06T09:00:00+00:00",
        )
        self.add_signal(
            "b", "telegram-feed", "2026-12-06T09:05:00+00:00",
        )

        self.assertEqual(
            count_independent_sources(self.ledger.db, "a"),
            1,
        )


if __name__ == "__main__":
    unittest.main()
