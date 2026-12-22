from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch
from portfolio_engine.paper.advisory_review import review, validate_review, response_schema

NOW=datetime(2026,12,22,tzinfo=timezone.utc)
def envelope(**kw):
    return dict(research_only=True,trading_enabled=False,**kw)
def row(t,held=True,direction="SHORT"):
    return dict(ticker=t,held=held,direction=direction,position_thesis="test",financial_counterpoints=["test"])
def answer(t):
    return dict(ticker=t,verdict="insufficient",reason="test",check="test")
class AdvisoryTests(TestCase):
    def test_validate_exact_coverage(self):
        for result in ([],[answer("OTHER")],[answer("A"),answer("A")]):
            with self.assertRaises(ValueError):
                validate_review({"reviews":result},[row("A")])
        self.assertEqual(validate_review({"reviews":[answer("A")]},[row("A")]),[answer("A")])
    @patch.dict("os.environ",{"GIGACHAT_CREDENTIALS":"test"})
    @patch("portfolio_engine.fundamentals.issuer_analyst_research.call")
    def test_rotation_and_no_self_review(self,call):
        call.side_effect=lambda batch,*a,**kw: ([answer(r["ticker"]) for r in batch],"test")
        rows=[row(t) for t in "ABCD"]+[row("E",False),row("F",False)]
        selection=envelope(batches=[dict(provider="gigachat",selection={"open":[dict(ticker="E",reason="test",risk="test")]}),
                                    dict(provider="groq",selection={"open":[dict(ticker="F",reason="test",risk="test")]})])
        first=review(rows,selection,{},NOW,limit=3)
        self.assertEqual([r["ticker"] for r in first["reviews"]],list("ABC"))
        self.assertEqual(first["pending"],["D","F"])
        self.assertFalse(any(r["independence_confirmed"] for r in first["reviews"]))
        second=review(rows,selection,first,NOW,limit=3)
        self.assertEqual([r["ticker"] for r in second["reviews"]],["D","F"])
        self.assertTrue(second["reviews"][1]["independence_confirmed"])
        self.assertEqual(len(second["latest"]),5)
        self.assertEqual(review(rows,selection,second,NOW)["status"],"no_changed_candidates")
        self.assertEqual(call.call_count,2)
    @patch.dict("os.environ",{"GIGACHAT_CREDENTIALS":"test"})
    @patch("portfolio_engine.fundamentals.issuer_analyst_research.call",side_effect=ValueError("bad output"))
    def test_failure_is_advisory(self,call):
        result=review([row("A")],envelope(batches=[]),{},NOW)
        self.assertEqual(result["status"],"unavailable")
        self.assertEqual(result["pending"],["A"])
        self.assertEqual(result["latest"],{})
        self.assertFalse(result["trading_enabled"])

    def test_schema_exact_batch(self):
        schema=response_schema([row("A"),row("B")])
        reviews=schema["properties"]["reviews"]
        self.assertEqual((reviews["minItems"],reviews["maxItems"]),(2,2))
        self.assertEqual(reviews["items"]["properties"]["ticker"]["enum"],["A","B"])
        self.assertFalse(reviews["items"]["additionalProperties"])
    @patch.dict("os.environ",{"GIGACHAT_CREDENTIALS":"test"})
    @patch("portfolio_engine.fundamentals.issuer_analyst_research.call",return_value=([answer("A")],"test"))
    def test_schema_sent_to_provider(self,call):
        result=review([row("A")],envelope(batches=[]),{},NOW)
        self.assertEqual(result["status"],"complete")
        self.assertEqual(call.call_args.kwargs["response_schema"],response_schema([row("A")]))
