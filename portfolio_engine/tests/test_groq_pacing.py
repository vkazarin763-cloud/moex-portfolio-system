from unittest import TestCase
from unittest.mock import patch
from portfolio_engine.paper.groq_pacing import GroqPacer,seconds
from portfolio_engine.paper.experimental import select
from portfolio_engine.fundamentals import issuer_analyst_research as ai

class PacingTests(TestCase):
    def make(self,deadline=300):
        now=[0.]
        def sleep(s): now[0]+=s
        return GroqPacer(deadline,clock=lambda:now[0],sleep=sleep),now

    def test_reset_duration(self):
        self.assertAlmostEqual(seconds("3h36m0s"),12960)
        self.assertAlmostEqual(seconds("53.4s"),53.4)
        self.assertAlmostEqual(seconds("500ms"),.5)
        self.assertIsNone(seconds("invalid"))
        self.assertEqual(seconds("7"),7)

    def test_wait_for_token_reset(self):
        p,now=self.make()
        self.assertTrue(p.before())
        p.observe(200,{"x-ratelimit-remaining-tokens":"1000","x-ratelimit-reset-tokens":"53s"})
        self.assertTrue(p.before())
        self.assertEqual(now[0],54)
        self.assertEqual(p.summary()["wait_seconds"],54)

    def test_daily_exhaustion_does_not_sleep(self):
        p,now=self.make()
        self.assertTrue(p.before())
        p.observe(429,{"x-ratelimit-remaining-requests":"0","x-ratelimit-reset-requests":"3h"})
        self.assertFalse(p.before())
        self.assertEqual(now[0],0)

    @patch.dict("os.environ",{"GROQ_API_KEY":"test","GIGACHAT_CREDENTIALS":"test"})
    @patch("portfolio_engine.fundamentals.issuer_analyst_research.call")
    def test_retry_429_then_groq_success(self,call):
        p,now=self.make()
        def fake(batch,provider,**kw):
            self.assertEqual(provider,"groq")
            if call.call_count==1:
                kw["on_limits"](429,{"retry-after":"4","x-ratelimit-reset-tokens":"40s"})
                raise ai.ProviderRateLimit()
            return {"open":[],"close":[]},"test"
        call.side_effect=fake
        result=select([{"ticker":"A","open_candidate":True}],{},pacer=p)
        self.assertEqual(result["provider"],"groq")
        self.assertEqual(call.call_count,2)
        self.assertEqual(now[0],41)

    @patch.dict("os.environ",{"GROQ_API_KEY":"test","GIGACHAT_CREDENTIALS":"test"})
    @patch("portfolio_engine.fundamentals.issuer_analyst_research.call")
    def test_no_retry_after_moderation(self,call):
        p,_=self.make()
        call.side_effect=ai.ProviderModeration()
        result=select([{"ticker":"A","open_candidate":True}],{},pacer=p)
        self.assertEqual(result["status"],"unavailable")
        self.assertEqual(call.call_count,1)
