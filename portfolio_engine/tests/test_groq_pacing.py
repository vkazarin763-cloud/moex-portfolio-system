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


class QuotaDiagnosticTests(TestCase):
    def response(self,message,headers=None):
        from unittest.mock import Mock
        r=Mock(status_code=429,headers=headers or {})
        r.json.return_value={"error":{"message":message}}
        return r

    def test_explicit_daily_and_oversize(self):
        from portfolio_engine.fundamentals.groq_limits import quota_diagnostic
        d=quota_diagnostic(self.response("Rate limit reached on tokens per day (TPD): Limit 200,000, Used 198,000, Requested 3,000. Please try again in 1h2m3s."))
        self.assertEqual(d,dict(dimension="TPD",reason="TPD",limit=200000,used=198000,requested=3000,retry_in="1h2m3s"))
        d=quota_diagnostic(self.response("Rate limit reached on tokens per minute (TPM): Limit 8000, Used 0, Requested 9000."))
        self.assertEqual(d["reason"],"request_too_large")
        self.assertEqual(d["requested"],9000)
        self.assertEqual(quota_diagnostic(self.response("Rate limit on input tokens per minute (ITPM): Limit 6000, Requested 7000"))["dimension"],"ITPM")

    def test_unknown_does_not_invent_daily_limit_or_log_body(self):
        from portfolio_engine.fundamentals.groq_limits import quota_diagnostic
        d=quota_diagnostic(self.response("Private abc-secret text",{"x-ratelimit-remaining-tokens":"8000","x-ratelimit-remaining-requests":"88"}))
        self.assertEqual(d,dict(dimension="unknown",reason="unknown",retry_in=None))
        self.assertEqual(quota_diagnostic(self.response("",{"x-ratelimit-remaining-requests":"0"}))["reason"],"RPD")

    def test_local_budget_and_daily_marker(self):
        from datetime import datetime,timezone
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import json
        from portfolio_engine.fundamentals.groq_limits import local_budget,remember_daily_limit
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"usage.jsonl"
            prior=Path(tmp)/"previous.json"
            now=datetime(2026,12,31,9,tzinfo=timezone.utc)
            prior.write_text(json.dumps({"date_msk":"2026-12-31","daily":{"groq":190000}}))
            path.write_text(json.dumps({"provider":"groq","total_tokens":5000})+"\n"+json.dumps({"provider":"gigachat","total_tokens":99999})+"\n")
            self.assertEqual(local_budget(path,prior_path=prior,now=now),(195000,"local_daily_budget"))
            prior.write_text(json.dumps({"date_msk":"2026-12-30","daily":{"groq":190000}}))
            self.assertEqual(local_budget(path,prior_path=prior,now=now),(5000,None))
            remember_daily_limit(path,"TPD")
            self.assertEqual(local_budget(path,prior_path=prior,now=now)[1],"provider_daily_limit_this_run")

    def test_daily_stops_immediately_and_unknown_is_bounded(self):
        p=GroqPacer(1000,clock=lambda:0,sleep=lambda _:self.fail("unexpected sleep"))
        p.reject("TPD","1h")
        self.assertFalse(p.before())
        self.assertEqual(p.summary()["blocked_reason"],"TPD")
        p=GroqPacer(1000,clock=lambda:0,sleep=lambda _:None)
        for _ in range(3):
            p.reject("unknown")
        self.assertFalse(p.before())
        self.assertEqual(p.summary()["blocked_reason"],"repeated_unknown_429")

    @patch.dict("os.environ",{"GROQ_API_KEY":"test","PORTFOLIO_USAGE_FILE":""})
    @patch("portfolio_engine.fundamentals.issuer_analyst_research.requests.post")
    @patch("builtins.print")
    @patch("portfolio_engine.fundamentals.synthesis_budget.reserve",return_value=(None,None,None))
    @patch("portfolio_engine.fundamentals.synthesis_budget.settle")
    def test_call_diagnostics_do_not_emit_message(self,settle,reserve,printer,post):
        post.return_value=self.response("Rate limit on tokens per day (TPD): Limit 200000, Used 199999, Requested 2000. SECRET_TEST")
        with self.assertRaises(ai.ProviderRateLimit) as error:
            ai.call([{"ticker":"A"}],"groq")
        self.assertEqual(error.exception.reason,"TPD")
        self.assertIn("GROQ 429 DIAGNOSTIC",str(printer.call_args_list))
        self.assertNotIn("SECRET_TEST",str(printer.call_args_list))

    @patch.dict("os.environ",{"GROQ_API_KEY":"test","GIGACHAT_CREDENTIALS":""})
    @patch("portfolio_engine.fundamentals.issuer_analyst_research.call")
    def test_oversize_splits_without_dropping_issuers(self,call):
        from portfolio_engine.paper.experimental import select_batches
        seen=[]
        def fake(batch,provider,**kwargs):
            seen.append([r["ticker"] for r in batch])
            if len(batch)>1:
                raise ai.ProviderRateLimit("request_too_large")
            return {"open":[],"close":[]},"test"
        call.side_effect=fake
        rows=[{"ticker":t,"held":False,"open_candidate":True} for t in ("A","B","C","D")]
        result=select_batches(rows,{},paced=False)
        self.assertEqual(result["status"],"completed")
        self.assertEqual(set(result["reviewed_tickers"]),{"A","B","C","D"})
        self.assertEqual(len(seen),7)

    @patch.dict("os.environ",{"GROQ_API_KEY":"test","GIGACHAT_CREDENTIALS":""})
    @patch("portfolio_engine.fundamentals.issuer_analyst_research.call")
    def test_explicit_daily_does_not_retry_other_batches(self,call):
        from portfolio_engine.paper.experimental import select_batches
        call.side_effect=ai.ProviderRateLimit("TPD")
        rows=[{"ticker":str(i),"held":False,"open_candidate":True} for i in range(8)]
        result=select_batches(rows,{},paced=True)
        self.assertEqual(call.call_count,1)
        self.assertEqual(len(result["deferred_tickers"]),8)
        self.assertEqual(result["groq_pacing"]["blocked_reason"],"TPD")

    @patch.dict("os.environ",{"GROQ_API_KEY":"test"})
    @patch("portfolio_engine.fundamentals.issuer_analyst_research.requests.post")
    def test_budget_stops_before_api_call(self,post):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import os
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"usage.jsonl"
            path.write_text('{"provider":"groq","total_tokens":193000}\n')
            with patch.dict(os.environ,{"PORTFOLIO_USAGE_FILE":str(path)}):
                with self.assertRaises(ai.ProviderRateLimit) as error:
                    ai.call([{"ticker":"A"}],"groq")
            self.assertEqual(error.exception.reason,"local_daily_budget")
            post.assert_not_called()
