import unittest
from portfolio_engine.data.finam_news import normalize_news_page, normalize_news_item, FinamNewsError


class FinamNewsTests(unittest.TestCase):
    def item(self, version=1, deleted=False, title="Company results"):
        return {"id": 10, "version": version, "source": "finam", "title": title,
                "text": "Revenue declined", "published_at": {"seconds": 1000, "nanos": 0},
                "received_at": {"seconds": 1001, "nanos": 0}, "symbols": ["SBER@MISX"],
                "deleted": deleted, "url": "https://example.test/news"}

    def test_normalizes_timestamp_and_symbols(self):
        event = normalize_news_item(self.item())
        self.assertEqual(event.published_at.timestamp(), 1000)
        self.assertEqual(event.symbols, ("SBER@MISX",))

    def test_latest_version_wins_and_deletion_is_preserved(self):
        events, cursor = normalize_news_page({"items": [self.item(1), self.item(2, True)], "next_cursor": "next"})
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0].deleted)
        self.assertEqual(events[0].title, "")
        self.assertEqual(cursor, "next")

    def test_missing_publication_time_is_allowed_for_deletion(self):
        raw = self.item(deleted=True)
        raw["published_at"] = None
        self.assertIsNone(normalize_news_item(raw).published_at)

    def test_invalid_nanos_rejected(self):
        raw = self.item()
        raw["published_at"]["nanos"] = 1_000_000_000
        with self.assertRaises(FinamNewsError):
            normalize_news_item(raw)

    def test_malformed_page_rejected(self):
        with self.assertRaises(FinamNewsError):
            normalize_news_page({"items": {}})


if __name__ == "__main__":
    unittest.main()
