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
