import unittest
from datetime import date
from portfolio_engine.fundamentals.archive_replay_queue import select
from portfolio_engine.fundamentals.integrated_issuer_research import record_revision

def row(ticker="A", **kwargs):
    return dict(dict(issuer=ticker,ticker=ticker,year=2026,months=6,
                     approved=False,eligible=False,ifrs_indicator=True,
                     identity_candidate={"alias":ticker},issues=[],
                     observations={"revenue":{}, "cfo":{}}), **kwargs)

class ReplayQueueTests(unittest.TestCase):
    def run_select(self, rows, audit=None, priority=(), limit=10):
        return select({"progress":rows},audit or {},set(priority),date(2026,12,21),limit)

    def test_priority_and_limit(self):
        rows={str(i):row(str(i)) for i in range(15)}
        result=self.run_select(rows,priority=["14"])
        self.assertEqual(len(result),10)
        self.assertEqual(result[0]["ticker"],"14")
        self.assertTrue(all(not r["eligible"] for r in result))

    def test_exact_revision(self):
        r=row()
        audit={"a":{"revision":record_revision(r),"status":"reproduced"}}
        self.assertEqual(self.run_select({"a":r},audit),[])
        self.assertEqual(len(self.run_select({"a":dict(r,attempts=2)},audit)),1)

    def test_exclusions(self):
        rows={"old":row(year=2025),"error":row(issues=["identity"]),
              "ocr":row(ocr={}),"no_ifrs":row(ifrs_indicator=False),
              "empty":row(observations={}),"future":row(year=2027)}
        self.assertEqual(self.run_select(rows),[])

    def test_reject_promotion(self):
        with self.assertRaises(ValueError):
            self.run_select({"a":row(approved=True)})
        with self.assertRaises(ValueError):
            self.run_select({},limit=11)

if __name__ == "__main__":
    unittest.main()
