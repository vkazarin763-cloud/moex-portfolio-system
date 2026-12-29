import unittest
from datetime import datetime, timedelta, timezone, date
from decimal import Decimal as D
from portfolio_engine.paper.quality_report import top_of_book, valuation, benchmarks
from portfolio_engine.fundamentals.archive_replay_queue import select
from portfolio_engine.tests.test_archive_replay_queue import row

NOW=datetime(2026,12,24,15,0,tzinfo=timezone.utc)

def quote(bid="100",ask="100.1",ago=10):
    return dict(bid=bid,ask=ask,timestamp=(NOW-timedelta(seconds=ago)).isoformat())

def book():
    return dict(cash="900", equity="1000", initial="1000", valuation_complete=False,
                fills=[{"id":"paper-first"}],positions={"A":{"qty":2},"B":{"qty":-1}})

class QualityTests(unittest.TestCase):
    def test_book_source_timestamp_not_receipt(self):
        rows=[{"price":{"value":"100"},"buy_size":{"value":"3"},"timestamp":(NOW-timedelta(seconds=20)).isoformat()},
              {"price":{"value":"100.1"},"sell_size":{"value":"2"},"timestamp":(NOW-timedelta(seconds=10)).isoformat()}]
        q=top_of_book({"symbol":"A@MISX","orderbook":{"rows":rows}},"A@MISX")
        self.assertEqual(q["timestamp"],(NOW-timedelta(seconds=20)).isoformat())
        with self.assertRaises(ValueError):
            top_of_book({"symbol":"B@MISX","orderbook":{"rows":rows}},"A@MISX")

    def test_separate_overlay_never_executes(self):
        b=book()
        fallback=quote("99","99.1")
        fallback["newest_timestamp"]=fallback["timestamp"]
        result=valuation(b,{"A":quote(),"B":quote(ago=400)},{"B":fallback},NOW)
        self.assertTrue(result["complete"])
        self.assertEqual(result["marks"]["B"]["source"],"finam_orderbook")
        self.assertEqual(D(result["equity"]),D("1000.9"))
        self.assertFalse(result["execution_allowed"])
        self.assertEqual(b["equity"],"1000")
        self.assertFalse(b["valuation_complete"])

    def test_stale_crossed_and_future_holdings_are_missing(self):
        b=book()
        fallback=quote("101","100")
        fallback["newest_timestamp"]=fallback["timestamp"]
        result=valuation(b,{"A":quote(ago=400),"B":quote(ago=-1)},{"A":fallback},NOW)
        self.assertFalse(result["complete"])
        self.assertEqual(result["missing"],["A","B"])
        self.assertIsNone(result["equity"])

    def test_unsourced_indices_never_seed_or_replace_history(self):
        b=book()
        rows={"IMOEX":dict(price="100",at=NOW.isoformat())}
        first=benchmarks(b,NOW.isoformat(),rows,{})
        self.assertEqual(first["IMOEX"]["status"],"comparison_blocked")
        self.assertIsNone(first["IMOEX"]["baseline"])
        old={"at":NOW.isoformat(),"price":"99","valuation_complete":False}
        b["valuation_complete"]=True
        later=benchmarks(b,NOW.isoformat(),rows,{"benchmarks":{"IMOEX":{"baseline":old}}})
        self.assertEqual(later["IMOEX"]["baseline"],old)
        self.assertFalse(later["IMOEX"]["synchronous"])
        self.assertNotIn("model_return_pct",later["IMOEX"])

    def test_held_priority_keeps_review_gates(self):
        rows={"a":row("A"),"b":row("B"),"c":row("C",issues=["identity"])}
        result=select({"progress":rows},{},{"A"},date(2026,12,21),limit=2,held={"B","C"})
        self.assertEqual([x["ticker"] for x in result],["B","A"])
        self.assertTrue(result[0]["held"])
        self.assertTrue(all(not x["eligible"] for x in result))

if __name__=="__main__":
    unittest.main()
