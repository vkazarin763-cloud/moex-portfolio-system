import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from signal_hub.research_archive import ResearchArchive
from signal_hub.tpulse_research import (
    TPULSE_SOURCE,
    _feed_state,
    _published_at,
    collect_tpulse_research,
)


def _html(items, has_next=False):
    state = {
        "stores": {
            "seoSsrData": {
                "pulseGetMainPage": {
                    "feed": {
                        "isError": False,
                        "data": {
                            "items": items,
                            "hasNext": has_next,
                            "nextCursor": "cursor" if has_next else None,
                        },
                    }
                }
            }
        }
    }
    return (
        '<html><head><title>Пульс</title></head><body>'
        '<script id="__TRAMVAI_STATE__" type="application/json">'
        + json.dumps(state, ensure_ascii=False)
        + "</script></body></html>"
    )


class FakeResponse:
    status_code = 200
    url = "https://www.tbank-online.com/invest/pulse/"
    headers = {"Content-Type": "text/html"}

    def __init__(self, text):
        self.text = text
        self.content = text.encode("utf-8")

    def raise_for_status(self):
        return None


class TPulseResearchCollectorTests(unittest.TestCase):
    def test_public_feed_posts_are_saved_only_to_research_archive(self):
        posts = [
            {
                "discriminator": "post",
                "id": "post-123",
                "version": 1,
                "publishedAt": "2026-12-07T18:52:26.613Z",
                "publicationStatus": "published",
                "owner": {
                    "id": "author-1",
                    "nickname": "trader_one",
                    "displayName": "Trader One",
                },
                "content": {
                    "discriminator": "simple",
                    "body": "Интрадей. Открываю SHORT $NVTK. Вход 1010, стоп 1030, цель 980.",
                },
            },
            {
                "discriminator": "post",
                "id": "post-456",
                "version": 1,
                "publishedAt": "2026-12-07T18:50:00Z",
                "publicationStatus": "published",
                "owner": {"nickname": "market_news"},
                "content": {
                    "discriminator": "simple",
                    "body": "Обзор рынка: сегодня индекс Мосбиржи снизился.",
                },
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            archive = ResearchArchive(Path(tmp) / "tpulse.sqlite3")
            html = _html(posts, has_next=True)
            with patch(
                "signal_hub.tpulse_research.requests.get",
                return_value=FakeResponse(html),
            ):
                result = collect_tpulse_research(archive)

            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["posts_found"], 2)
            self.assertEqual(result["posts_saved"], 2)
            self.assertEqual(result["trade_candidates"], 1)
            self.assertEqual(result["by_direction"]["SHORT"], 1)
            self.assertTrue(result["partial_feed"])
            self.assertFalse(result["scoring_eligible"])
            row = archive.db.execute(
                "SELECT source,author,instrument,direction,horizon,source_url "
                "FROM research_ideas WHERE author='Trader One'"
            ).fetchone()
            self.assertEqual(row[0], TPULSE_SOURCE)
            self.assertEqual(row[1], "Trader One")
            self.assertEqual(row[2], "NVTK@MISX")
            self.assertEqual(row[3], "SHORT")
            self.assertEqual(row[4], "intraday")
            self.assertIn("/trader_one/post-123/", row[5])
            archive.close()

    def test_candidates_require_explicit_direction_matched_opening_intent(self):
        posts = []
        examples = [
            ("review", "Обзор рынка: SHORT $NVTK. Вход 1010, стоп 1030, цель 980."),
            ("watch", "Если NVTK пробьет 1010, можно рассмотреть SHORT."),
            ("closed", "Закрыл SHORT $NVTK с прибылью."),
            ("negated-buy", "Не покупаю SBER. Вход 250, стоп 245."),
            ("unconfirmed-position", "Открываю позицию по SBER, LONG пока не подтверждён."),
            ("short-open", "Открываю SHORT $NVTK. Вход 1010, стоп 1030."),
            ("long-open", "Покупаю SBER. Вход 250, стоп 245."),
        ]
        for post_id, body in examples:
            posts.append({
                "discriminator": "post",
                "id": post_id,
                "version": 1,
                "publishedAt": "2026-12-07T18:52:26Z",
                "publicationStatus": "published",
                "owner": {"nickname": "author_" + post_id},
                "content": {"discriminator": "simple", "body": body},
            })

        with tempfile.TemporaryDirectory() as tmp:
            archive = ResearchArchive(Path(tmp) / "tpulse.sqlite3")
            with patch(
                "signal_hub.tpulse_research.requests.get",
                return_value=FakeResponse(_html(posts)),
            ):
                result = collect_tpulse_research(archive)

            self.assertEqual(result["posts_saved"], 7)
            self.assertEqual(result["trade_candidates"], 2)
            self.assertEqual(result["by_direction"]["SHORT"], 1)
            self.assertEqual(result["by_direction"]["LONG"], 1)
            candidates = archive.db.execute(
                "SELECT author FROM research_ideas "
                "WHERE json_extract(metadata, '$.trade_candidate_for_review') = 1"
            ).fetchall()
            self.assertEqual(
                {row[0] for row in candidates},
                {"author_short-open", "author_long-open"},
            )
            archive.close()

    def test_repeat_run_is_deduplicated_by_post_and_version(self):
        post = {
            "discriminator": "post",
            "id": "post-123",
            "version": 1,
            "publishedAt": "2026-12-07T18:52:26Z",
            "owner": {"nickname": "trader_one"},
            "content": {
                "discriminator": "simple",
                "body": "SHORT $NVTK, торговая идея.",
            },
        }
        html = _html([post])
        with tempfile.TemporaryDirectory() as tmp:
            archive = ResearchArchive(Path(tmp) / "tpulse.sqlite3")
            with patch(
                "signal_hub.tpulse_research.requests.get",
                return_value=FakeResponse(html),
            ):
                first = collect_tpulse_research(archive)
                second = collect_tpulse_research(archive)
            self.assertEqual(first["posts_saved"], 1)
            self.assertEqual(second["posts_saved"], 0)
            self.assertEqual(second["duplicates"], 1)
            archive.close()

    def test_response_bytes_are_decoded_as_utf8_not_requests_guessed_text(self):
        post = {
            "discriminator": "post",
            "id": "utf8-post",
            "version": 1,
            "publishedAt": "2026-12-07T18:52:26Z",
            "owner": {"nickname": "russian_author"},
            "content": {
                "discriminator": "simple",
                "body": "Покупка SBER — торговая идея",
            },
        }
        html = _html([post])
        response = FakeResponse(html)
        response.text = html.encode("utf-8").decode("latin-1")
        with tempfile.TemporaryDirectory() as tmp:
            archive = ResearchArchive(Path(tmp) / "tpulse.sqlite3")
            with patch(
                "signal_hub.tpulse_research.requests.get",
                return_value=response,
            ):
                result = collect_tpulse_research(archive)
            row = archive.db.execute(
                "SELECT raw_text FROM research_ideas WHERE author='russian_author'"
            ).fetchone()
            self.assertEqual(result["posts_saved"], 1)
            self.assertEqual(row[0], "Покупка SBER — торговая идея")
            self.assertNotIn("Ð", row[0])
            archive.close()

    def test_cursor_is_not_sent_to_undocumented_endpoint(self):
        html = _html([], has_next=True)
        with tempfile.TemporaryDirectory() as tmp:
            archive = ResearchArchive(Path(tmp) / "tpulse.sqlite3")
            with patch(
                "signal_hub.tpulse_research.requests.get",
                return_value=FakeResponse(html),
            ) as get:
                result = collect_tpulse_research(archive)
            self.assertEqual(get.call_count, 1)
            self.assertEqual(
                result["pagination_status"],
                "cursor_present_but_no_documented_public_next_url",
            )
            archive.close()

    def test_missing_ssr_state_fails_closed(self):
        with self.assertRaises(ValueError):
            _feed_state("<html><body>Pulse is loading</body></html>")

    def test_publication_timestamp_is_normalized_to_utc(self):
        self.assertEqual(
            _published_at("2026-12-07T21:52:26+03:00"),
            "2026-12-07T18:52:26+00:00",
        )


if __name__ == "__main__":
    unittest.main()
