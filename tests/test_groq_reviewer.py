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
                "finish_reason": "stop",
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


class GroqOutputBudgetTests(unittest.TestCase):
    def test_review_prompt_includes_verified_trade_plan_and_source_levels(self):
        candidate = {
            "instrument": "SBER@MISX", "direction": "LONG",
            "raw_text": "SBER LONG",
            "trade_plan": {"available": True, "entry": 250.0, "stop": 245.0,
                           "targets": [257.5, 260.0]},
        }
        with patch("signal_hub.agents.groq.urllib.request.urlopen",
                   return_value=FakeGroqResponse()) as urlopen:
            GroqReviewer(api_key="test-key", model="test-model").review(candidate)
        payload = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
        user_content = payload["messages"][1]["content"]
        self.assertIn('"trade_plan"', user_content)
        self.assertIn('"stop": 245.0', user_content)
        system = payload["messages"][0]["content"]
        self.assertIn("не угадывай уровни", system)

    def test_prompt_distinguishes_d1_confirmation_from_h1_target_trend(self):
        candidate = {
            "instrument": "X5Z6@RTSX", "direction": "SHORT",
            "raw_text": "Independent Finam market scan",
            "technical_confirmation": {"trend_confirmed": True},
            "trade_plan": {"available": True, "trend": "not_aligned"},
        }
        with patch("signal_hub.agents.groq.urllib.request.urlopen",
                   return_value=FakeGroqResponse()) as urlopen:
            GroqReviewer(api_key="test-key", model="test-model").review(candidate)
        payload = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
        system = payload["messages"][0]["content"]
        self.assertIn("D1", system)
        self.assertIn("H1", system)
        self.assertIn("без логического противоречия", system)

    def test_review_uses_balanced_output_budget(self):
        with patch("signal_hub.agents.groq.urllib.request.urlopen",
                   return_value=FakeGroqResponse()) as urlopen:
            reviewer = GroqReviewer(api_key="test-key", model="test-model")
            reviewer.review({"instrument": "SBER@MISX", "direction": "LONG"})
        request = urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["max_tokens"], 320)

    def test_length_finish_reason_is_reported_as_truncation(self):
        class TruncatedResponse(FakeGroqResponse):
            def read(self):
                return json.dumps({
                    "usage": {"prompt_tokens": 100, "completion_tokens": 220, "total_tokens": 320},
                    "choices": [{"finish_reason": "length", "message": {"content": "{"}}],
                }).encode("utf-8")
        with patch("signal_hub.agents.groq.urllib.request.urlopen", return_value=TruncatedResponse()):
            reviewer = GroqReviewer(api_key="test-key", model="test-model")
            with self.assertRaisesRegex(RuntimeError, "truncated at max_tokens"):
                reviewer.review({"instrument": "SBER@MISX", "direction": "LONG"})
