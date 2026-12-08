import unittest

from signal_hub.agents.core import AgentOpinion
from signal_hub.agents.providers import FallbackAIReviewer


class FakeReviewer:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = 0

    def review(self, candidate):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


class FallbackProviderTests(unittest.TestCase):
    def setUp(self):
        self.approved = AgentOpinion("ai_reviewer_gigachat", "approve", 88, ("ok",))

    def test_uses_gigachat_when_groq_raises(self):
        groq = FakeReviewer(error=RuntimeError("403"))
        giga = FakeReviewer(result=self.approved)
        result = FallbackAIReviewer(groq, giga).review({})
        self.assertEqual(result.agent, "ai_reviewer_gigachat")
        self.assertEqual(groq.calls, 1)
        self.assertEqual(giga.calls, 1)

    def test_does_not_spend_gigachat_tokens_when_groq_returns_uncertain(self):
        uncertain = AgentOpinion("ai_reviewer_groq", "uncertain", 20, ("uncertain",))
        groq = FakeReviewer(result=uncertain)
        giga = FakeReviewer(result=self.approved)
        result = FallbackAIReviewer(groq, giga).review({})
        self.assertEqual(result.verdict, "uncertain")
        self.assertEqual(giga.calls, 0)

    def test_gigachat_can_be_primary_when_groq_not_configured(self):
        giga = FakeReviewer(result=self.approved)
        result = FallbackAIReviewer(None, giga).review({})
        self.assertEqual(result.agent, "ai_reviewer_gigachat")
        self.assertEqual(giga.calls, 1)

    def test_both_fail_closed(self):
        reviewer = FallbackAIReviewer(
            FakeReviewer(error=RuntimeError("groq")),
            FakeReviewer(error=RuntimeError("gigachat")),
        )
        with self.assertRaisesRegex(RuntimeError, "Both AI providers failed") as raised:
            reviewer.review({})
        self.assertIn("primary=groq", str(raised.exception))
        self.assertIn("fallback=gigachat", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
