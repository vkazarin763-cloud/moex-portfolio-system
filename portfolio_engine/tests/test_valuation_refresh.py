import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from portfolio_engine.paper.valuation_refresh import evaluate,quote_row

NOW=datetime(2026,12,25,15,tzinfo=timezone.utc)

def quote(bid="99.9",ask="100",ago=5):
    return dict(bid=bid,ask=ask,timestamp=(NOW-timedelta(seconds=ago)).isoformat())

def paper():
    old=(NOW-timedelta(days=1)).isoformat()
    return dict(research_only=True,trading_enabled=False,observed_at=old,book=dict(
        initial="1000",cash="900",exchange="0",positions={"A":{"qty":2,"mark":"99","mark_at":old},
            "B":{"qty":-1,"mark":"100","mark_at":old}},fills=[
        {"price":"100","qty":2},{"price":"100","qty":-1}]))

class RefreshTests(unittest.TestCase):
    def test_complete_liquidation_math_and_unchanged_ledger(self):
        state=paper()
        before=deepcopy(state)
        r=evaluate(state,42,{"A":quote(),"B":quote("99","99.1")},{},NOW)
        self.assertEqual(state,before)
        self.assertTrue(r["complete"])
        self.assertFalse(r["execution_allowed"])
        self.assertEqual(D(r["totals"]["model_equity"]),D("1000.7"))
        self.assertLess(D(r["totals"]["indicative_liquidation_pnl"]),D(".7"))
        self.assertNotEqual(r["source_observed_at"],r["valuation_at"])

    def test_missing_quote_does_not_invent_full_equity(self):
        r=evaluate(paper(),42,{"A":quote(),"B":quote(ago=121)},{},NOW)
        self.assertFalse(r["complete"])
        self.assertEqual(r["count"],1)
        self.assertIsNone(r["totals"])
        self.assertIn("B",r["missing"])

    def test_side_time_and_identity(self):
        raw=dict(symbol="A@MISX",quote=dict(timestamp=NOW.isoformat(),
            bid={"value":"99.9"},ask={"value":"100"},
            bid_time=(NOW-timedelta(seconds=20)).isoformat(),ask_time=(NOW-timedelta(seconds=5)).isoformat()))
        q=quote_row(raw,"A@MISX")
        self.assertEqual(q["timestamp"],(NOW-timedelta(seconds=20)).isoformat())
        self.assertEqual(q["timestamp_basis"],"both_quote_sides")
        with self.assertRaises(ValueError): quote_row(raw,"B@MISX")

    def test_conflicting_or_older_quote_is_not_a_new_mark(self):
        p=paper()
        p["book"]["positions"]["A"]["mark_at"]=(NOW-timedelta(seconds=4)).isoformat()
        for q in (quote(ago=5),quote(ago=4)):
            r=evaluate(p,42,{"A":q,"B":quote()},{},NOW)
            self.assertNotIn("A",r["marks"])

if __name__=="__main__":unittest.main()
