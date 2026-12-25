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

    def test_benchmarks_first_paired_observation(self):
        b=book()
        rows={k:dict(price="100",at=NOW.isoformat()) for k in ("IMOEX","RGBITR")}
        first=benchmarks(b,NOW.isoformat(),rows,{})
        self.assertEqual(D(first["IMOEX"]["model_return_pct"]),D(0))
        self.assertFalse(first["IMOEX"]["complete_marks"])
        next_time=NOW+timedelta(days=1)
        rows={"IMOEX":dict(price="101",at=next_time.isoformat()),
              "RGBITR":dict(price="100.5",at=next_time.isoformat())}
        b["equity"]="1020"
        result=benchmarks(b,next_time.isoformat(),rows,{"benchmarks":first})
        self.assertEqual(D(result["IMOEX"]["excess_pct_points"]),D(1))
        self.assertEqual(D(result["RGBITR"]["excess_pct_points"]),D("1.5"))

    def test_delayed_index_does_not_invent_baseline(self):
        r=benchmarks(book(),NOW.isoformat(),{"IMOEX":dict(price="100",at=(NOW-timedelta(hours=1)).isoformat())},{})
        self.assertEqual(r["IMOEX"]["status"],"index_unavailable")
        self.assertIsNone(r["IMOEX"]["baseline"])

    def test_provisional_baseline_is_replaced_only_at_complete_pair(self):
        b=book()
        rows={"IMOEX":dict(price="100",at=NOW.isoformat())}
        first=benchmarks(b,NOW.isoformat(),rows,{})
        later=NOW+timedelta(days=1)
        b.update(equity="1020",valuation_complete=True)
        delayed={"IMOEX":dict(price="101",at=(later-timedelta(minutes=10)).isoformat())}
        interim=benchmarks(b,later.isoformat(),delayed,{"benchmarks":first})
        self.assertEqual(interim["IMOEX"]["baseline"],first["IMOEX"]["baseline"])
        complete={"IMOEX":dict(price="101",at=later.isoformat())}
        second=benchmarks(b,later.isoformat(),complete,{"benchmarks":interim})
        self.assertTrue(second["IMOEX"]["complete_marks"])
        self.assertTrue(second["IMOEX"]["synchronous"])
        self.assertEqual(second["IMOEX"]["prior_provisional_baseline"],first["IMOEX"]["baseline"])
        self.assertEqual(D(second["IMOEX"]["model_return_pct"]),D(0))
        future=later+timedelta(days=1)
        b["equity"]="1030"
        third=benchmarks(b,future.isoformat(),{"IMOEX":dict(price="102",at=future.isoformat())},{"benchmarks":second})
        self.assertEqual(third["IMOEX"]["baseline"],second["IMOEX"]["baseline"])
        self.assertEqual(third["IMOEX"]["prior_provisional_baseline"],first["IMOEX"]["baseline"])

    def test_held_priority_keeps_review_gates(self):
        rows={"a":row("A"),"b":row("B"),"c":row("C",issues=["identity"])}
        result=select({"progress":rows},{},{"A"},date(2026,12,21),limit=2,held={"B","C"})
        self.assertEqual([x["ticker"] for x in result],["B","A"])
        self.assertTrue(result[0]["held"])
        self.assertTrue(all(not x["eligible"] for x in result))

if __name__=="__main__":
    unittest.main()
