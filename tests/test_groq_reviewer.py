import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from signal_hub.agents.groq import GroqReviewer


class FakeGroqResponse:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return (
            b'{"usage":{"prompt_tokens":210,"completion_tokens":40,"total_tokens":250},'
            b'"choices":[{"message":{"content":"{\\"verdict\\":\\"approve\\",'
            b'\\"confidence\\":85,\\"reasons\\":[\\"valid idea\\"],'
            b'\\"blockers\\":[]}"}]}'
        )


class GroqReviewerTests(unittest.TestCase):
    def test_default_model_uses_current_groq_replacement(self):
        with patch.dict("os.environ", {"GROQ_MODEL": ""}):
            reviewer = GroqReviewer(api_key="test-key")
        self.assertEqual(reviewer.model, "qwen/qwen3.8-27b")

    def test_records_provider_reported_token_usage(self):
        reviewer = GroqReviewer(api_key="test-key")
        with patch("urllib.request.urlopen", return_value=FakeGroqResponse()):
            opinion = reviewer.review({"instrument": "SBER@MISX", "direction": "LONG"})
        self.assertEqual(opinion.verdict, "approve")
        self.assertEqual(reviewer.usage_events, [{
            "prompt_tokens": 210, "completion_tokens": 40, "total_tokens": 250
        }])

    def test_http_error_exposes_provider_message_without_credentials(self):
        reviewer = GroqReviewer(api_key="do-not-log-this-key", model="retired-model")
        error = HTTPError(
            "https://api.groq.com/openai/v1/chat/completions",
            404,
            "Not Found",
            hdrs=None,
            fp=io.BytesIO(b'{"error":{"message":"model_not_found"}}'),
        )
        with patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, "model_not_found") as raised:
                reviewer.review({"instrument": "SBER@MISX", "direction": "LONG"})
        self.assertNotIn("do-not-log-this-key", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
