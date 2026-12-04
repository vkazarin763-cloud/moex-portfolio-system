import unittest
from datetime import datetime, timezone
from scripts.news_event_window_collector import iso, parse_ts, directly_mentions

class EventWindowHelpersTest(unittest.TestCase):
    def test_iso_utc(self):
        dt=datetime(2026,12,4,12,30,tzinfo=timezone.utc)
        self.assertEqual(iso(dt),"2026-12-04T12:30:00Z")
    def test_parse_timestamp(self):
        self.assertEqual(parse_ts("2026-12-04T12:30:00Z"),datetime(2026,12,4,12,30,tzinfo=timezone.utc))
        self.assertIsNone(parse_ts("bad"))
    def test_direct_title_mention(self):
        item={"title":"Сбербанк сообщил результаты"}
        self.assertTrue(directly_mentions(item,"SBER@MISX"))
        self.assertFalse(directly_mentions({"title":"Рынок акций растет"},"SBER@MISX"))

if __name__=="__main__": unittest.main()
