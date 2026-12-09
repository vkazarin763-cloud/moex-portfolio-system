import io
import json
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
        return json.dumps({
            "usage": {"prompt_tokens": 210, "completion_tokens": 40, "total_tokens": 250},
            "choices": [{
                "message": {
                    "content": json.dumps({
                        "verdict": "approve", "confidence": 85,
                        "reasons": ["valid idea"], "blockers": [],
                    })
                }
            }]
        }).encode("utf-8")


class GroqRequestHeadersTests(unittest.TestCase):
    def test_request_uses_descriptive_user_agent(self):
        with patch("signal_hub.agents.groq.urllib.request.urlopen",
                   return_value=FakeGroqResponse()) as urlopen:
            reviewer = GroqReviewer(api_key="test-key", model="test-model")
            reviewer.review({"instrument": "SBER@MISX", "direction": "LONG"})
        request = urlopen.call_args.args[0]
        self.assertIn("moex-portfolio-system/1.0", request.get_header("User-agent"))
