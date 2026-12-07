import tempfile
import unittest
from pathlib import Path

from signal_hub.ledger import Ledger


def signal(signal_id: str, author: str | None = None) -> dict:
    return {
        "signal_id": signal_id,
        "source": "tradingview",
        "source_url": "https://www.tradingview.com/chart/SBER/example/",
        "author": author,
        "published_at": "2026-12-07T10:00:00+00:00",
        "collected_at": "2026-12-07T10:01:00+00:00",
        "instrument": "SBER@MISX",
        "direction": "LONG",
        "horizon": None,
        "timeframe": None,
        "entry_text": None,
        "entry_price": None,
        "stop_price": None,
        "target_prices": [],
        "raw_text": "MOEX:SBER LONG breakout setup",
        "completeness": "complete",
        "parse_notes": [],
    }


class DuplicateProviderAuthorTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.temp_dir.name) / "signals.sqlite3")

    def tearDown(self):
        self.ledger.db.close()
        self.temp_dir.cleanup()

    def test_duplicate_promotes_author_when_canonical_row_is_unattributed(self):
        self.ledger.save_signal(signal("canonical"))
        self.ledger.save_signal(signal("later-copy", "alpha_trader"))

        canonical = self.ledger.db.execute(
            "SELECT author,provider_id FROM signals WHERE signal_id='canonical'"
        ).fetchone()
        observation = self.ledger.db.execute(
            """SELECT provider_id FROM signal_observations
               WHERE canonical_signal_id='canonical'"""
        ).fetchone()

        self.assertEqual(canonical[0], "alpha_trader")
        self.assertEqual(canonical[1], "tradingview:author:alpha_trader")
        self.assertEqual(observation[0], "tradingview:author:alpha_trader")

    def test_duplicate_does_not_replace_existing_canonical_author(self):
        self.ledger.save_signal(signal("canonical", "alpha_trader"))
        self.ledger.save_signal(signal("later-copy", "beta_trader"))

        canonical = self.ledger.db.execute(
            "SELECT author,provider_id FROM signals WHERE signal_id='canonical'"
        ).fetchone()

        self.assertEqual(canonical[0], "alpha_trader")
        self.assertEqual(canonical[1], "tradingview:author:alpha_trader")


if __name__ == "__main__":
    unittest.main()
