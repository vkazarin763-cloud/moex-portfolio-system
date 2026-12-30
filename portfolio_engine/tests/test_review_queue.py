import unittest
from portfolio_engine.fundamentals.review_queue import build,packet_id


def packet(**kw):
    return dict(research_only=True,trading_enabled=False,**kw)


class ReviewQueueTests(unittest.TestCase):
    def setUp(self):
        self.source = dict(issuer_key="X",tickers=["ABC"],execution_allowed=False,
                           analyst=dict(issuer_key="X",source={},facts=[{"prior":2}],
                                        review=dict(ticker="ABC",hypotheses=[])),
                           preliminary_metrics=dict(ticker="ABC",issuer_key="X",reasons=[]))
        self.entry = dict(ticker="ABC",issuer_key="X",hypothesis="LONG_RESEARCH",execution_allowed=False)
        self.note = dict(ticker="ABC",packet_sha256=packet_id(self.source,"ABC"),verdict="needs_evidence")

    def check_packet(self):
        notes=packet(reviewer="test",scope="synthetic",source_run=0,reviews=[self.note])
        return build(packet(rows=[self.source]),packet(rows=[self.entry]),notes=notes)["rows"][0]

    def test_exact_facts_only(self):
        result=self.check_packet()
        self.assertEqual(result["status"],"needs_evidence")
        self.assertFalse(result["gate_pass"] or result["execution_allowed"])
        self.source["analyst"]["facts"][0]["prior"]=3
        self.assertEqual(self.check_packet()["status"],"awaiting_review")
        self.assertIsNone(self.check_packet()["note"])

    def test_no_promotion(self):
        self.note["verdict"]="approved"
        with self.assertRaises(ValueError):
            self.check_packet()
        self.source["analyst"]["source"]["diagnostic_only"]=True
        self.assertEqual(self.check_packet()["status"],"diagnostic_only")
        self.source["analyst"]=None
        self.assertEqual(self.check_packet()["status"],"no_author")

    def test_identity(self):
        self.source["analyst"]["review"]["ticker"]="BAD"
        with self.assertRaises(ValueError):
            self.check_packet()
