import unittest
from decimal import Decimal as D
from arbitrage.intraday_research import experiment,pnl


def row(t,right,mode="strict_source_filter"):
    return dict(status=mode,observed_at_ms=t,source_book_ms=[t-100,t-100],
        request_intervals_ms=[[t-500,t],[t-400,t-100]],quantity_verified=False,
        exchange_freshness_verified=False,left_bid="100",left_ask="100.01",
        right_bid=str(right),right_ask=str(D(str(right))+D(".01")))


def sequence():
    return [row(10000+i*1000,"105.01" if i%2 else "105") for i in range(10)]+[row(20000,"107")]


class IntradayTests(unittest.TestCase):
    def test_roundtrip(self):
        r=experiment(sequence()+[row(21000,"104.90")],100,"strict_source_filter",30)
        self.assertEqual(r["counts"]["opened"],1)
        self.assertEqual(r["counts"]["closed"],1)
        self.assertEqual(r["wins"],1)

    def test_no_fill_on_gap(self):
        r=experiment(sequence()+[row(30000,"104.90")],100,"strict_source_filter",30)
        self.assertEqual(len(r["closed"]),0)
        self.assertEqual(r["unresolved"][0]["reason"],"gap")

    def test_end_unresolved(self):
        r=experiment(sequence(),100,"strict_source_filter",30)
        self.assertEqual(r["unresolved"][0]["reason"],"end_of_session")

    def test_reject_stale_strict(self):
        r=row(10000,"105")
        r["source_book_ms"]=[1,1]
        with self.assertRaises(ValueError):
            experiment([r],100,"strict_source_filter",30)

    def test_separate_evidence(self):
        with self.assertRaises(ValueError):
            experiment([row(10000,"105","consistent_only")],100,"strict_source_filter",30)

    def test_no_movement_costs_money(self):
        q=tuple(map(D,("100","101","105","106")))
        self.assertLess(pnl(q,q,True,100),0)
        self.assertLess(pnl(q,q,False,100),0)
