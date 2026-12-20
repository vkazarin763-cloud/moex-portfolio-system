import json
import os
import unittest
from urllib.error import URLError
from unittest.mock import patch
from publish import collect, message, telegram


class PublicationTest(unittest.TestCase):
    @patch.dict(os.environ, GITHUB_RUN_ID="1", GITHUB_RUN_ATTEMPT="2", HUNTER_SHA="abc")
    def test_summary(self):
        summary = dict(event="observer_summary", started_at="today", ended_at="later",
                       quotes={}, quote_stream={}, news_stream={}, order_books={},
                       impulse_candidates={}, volume_feature_coverage={},
                       paper={"strategy": dict(counts={}, closed=0, mean_net_pct=None)})
        record = collect(['{"event":"news","private":true}', json.dumps(summary)])
        self.assertNotIn("private", json.dumps(record))
        self.assertEqual(record["run_key"], "1-2")
        self.assertIn("не измерено", message(record))
        with patch.dict(os.environ, HUNTER_SEND="approved", TELEGRAM_BOT_TOKEN="fake", IMPULSE_TELEGRAM_CHAT_ID="1"), \
                patch("publish.urlopen") as post:
            post.return_value.__enter__.return_value.read.return_value = b'{"ok":true}'
            self.assertTrue(telegram(record))
            self.assertEqual(json.loads(post.call_args.args[0].data)["text"], message(record))

    def test_incomplete(self):
        with self.assertRaises(ValueError):
            collect([])

    def test_read_only_default(self):
        with patch.dict(os.environ, TELEGRAM_BOT_TOKEN="fake", IMPULSE_TELEGRAM_CHAT_ID="1",
                        HUNTER_SEND=""), patch("publish.urlopen") as post:
            post.return_value.__enter__.return_value.read.return_value = b'{"ok":true}'
            with patch("builtins.print"):
                self.assertFalse(telegram({}))
            self.assertTrue(post.call_args.args[0].endswith("/getMe"))

    @patch.dict(os.environ, TELEGRAM_BOT_TOKEN="fake", HUNTER_SEND="")
    @patch("publish.time.sleep")
    @patch("publish.urlopen", side_effect=URLError("offline"))
    def test_bounded_probe(self, post, sleep):
        with patch("builtins.print") as log:
            self.assertFalse(telegram({}))
        self.assertIn("::warning::", log.call_args.args[0])
        self.assertEqual(post.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
