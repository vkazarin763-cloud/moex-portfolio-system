import unittest
from decimal import Decimal as D
from arbitrage.live_basis import PAIRS
from arbitrage.live_paper import Experiment
from arbitrage.paper_journal import PaperJournal
from arbitrage.pricing import Book


class LivePaperTests(unittest.TestCase):
    def setUp(self):
        self.j = PaperJournal(":memory:")
        self.pair = PAIRS[4]
        self.e = Experiment(self.pair,self.j,min_samples=3,window=5)

    def tearDown(self):
        self.j.close()

    def feed(self,t,right=1000,age=10):
        self.e.observe({
            self.pair.left: Book(self.pair.left,D(1000),D(1001),0,0,t-age),
            self.pair.right: Book(self.pair.right,D(right),D(right+1),0,0,t-age)
        },t)

    def test_round_trip(self):
        for i,r in enumerate([1000,1001,999,1100],1):
            self.feed(i*1000,r)
        self.assertEqual(self.e.counts["opened"],1)
        self.feed(5000,998)
        self.assertEqual(self.e.counts["closed"],1)
        stats=self.j.summary()[("statistical","indicative_only","RUB")]
        self.assertEqual(stats["closed"],1)
        self.assertGreater(stats["net_cash"],0)

    def test_stale(self):
        self.feed(5000,age=3000)
        self.assertEqual(self.e.counts["stale"],1)
        self.assertFalse(self.j.summary())

    def test_warmup_and_no_variance(self):
        for i in range(1,8):
            self.feed(i*1000)
        self.assertEqual(self.e.counts["opened"],0)

    def test_gap_resets_baseline(self):
        for i,r in enumerate([1000,1001,999],1):
            self.feed(i*1000,r)
        self.feed(20000,1100)
        self.assertEqual(self.e.counts["opened"],0)
        self.assertEqual(len(self.e.history),1)
