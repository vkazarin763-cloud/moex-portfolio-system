import unittest
from unittest.mock import patch

from signal_hub.agents.gigachat import GigaChatReviewer


class FakeResponse:
    ok = True
    text = ""

    def json(self):
        return {
            "usage": {"prompt_tokens": 140, "completion_tokens": 25, "total_tokens": 165},
            "choices": [{
                "message": {
                    "content": (
                        '{"verdict":"approve","confidence":82,'
                        '"reasons":["осмысленная идея"],"blockers":[]}'
                    )
                }
            }]
        }


class GigaChatReviewerTests(unittest.TestCase):
    def test_default_model_is_current_low_cost_lite_model(self):
        reviewer = GigaChatReviewer(credentials="test-credentials", model=None)
        self.assertEqual(reviewer.model, "GigaChat-2")

    def test_uses_current_api_endpoint_and_requests_schema_constrained_json(self):
        reviewer = GigaChatReviewer(credentials="test-credentials")
        with patch.object(reviewer, "_token", return_value="test-access-token"):
            with patch("signal_hub.agents.gigachat.requests.post", return_value=FakeResponse()) as post:
                result = reviewer.review({
                    "instrument": "SBER@MISX",
                    "direction": "LONG",
                    "raw_text": "Покупка по тренду",
                })

        self.assertEqual(result.verdict, "approve")
        self.assertEqual(result.confidence, 82)
        self.assertEqual(reviewer.usage_events, [{
            "prompt_tokens": 140, "completion_tokens": 25, "total_tokens": 165
        }])
        self.assertEqual(post.call_args.args[0], "https://api.giga.chat/v1/chat/completions")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "GigaChat-2")
        schema_format = payload["response_format"]
        self.assertEqual(schema_format["type"], "json_schema")
        self.assertTrue(schema_format["strict"])
        self.assertIn("verdict", schema_format["schema"]["required"])


if __name__ == "__main__":
    unittest.main()
