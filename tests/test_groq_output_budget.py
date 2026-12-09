import json
import unittest
from unittest.mock import patch

from signal_hub.agents.groq import GroqReviewer


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps({
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
            "choices": [{
                "finish_reason": "stop",
                "message": {"content": json.dumps({
                    "verdict": "uncertain",
                    "confidence": 50,
                    "reasons": ["insufficient evidence"],
                    "blockers": [],
                })},
            }],
        }).encode("utf-8")


class GroqOutputBudgetTests(unittest.TestCase):
    def test_request_uses_bounded_output_token_budget(self):
        captured = {}

        def fake_urlopen(request, timeout):
            captured.update(json.loads(request.data.decode("utf-8")))
            return _Response()

        reviewer = GroqReviewer(api_key="test-key")
        with patch("signal_hub.agents.groq.urllib.request.urlopen", side_effect=fake_urlopen):
            reviewer.review({
                "source": "test",
                "source_url": "https://example.com/signal",
                "published_at": "2026-12-09T12:00:00+00:00",
                "instrument": "SBER@MISX",
                "direction": "LONG",
                "raw_text": "SBER LONG",
                "trade_plan": {"available": False},
            })

        self.assertEqual(captured["max_tokens"], 320)


if __name__ == "__main__":
    unittest.main()
