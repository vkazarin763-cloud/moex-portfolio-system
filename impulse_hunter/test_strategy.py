import unittest
from paper_coordinator import PaperCoordinator


class StrategyTest(unittest.TestCase):
    def setUp(self):
        self.log = []
        self.p = PaperCoordinator(lambda e, **kw: self.log.append(kw) if e == "trade_end" else None)
        self.c = dict(symbol="S", direction="UP", source_timestamp=100,
                      received_timestamp=100, observed_price=100, window_seconds=60,
                      volume_confirmed=True, change_pct=1, volume_feature={"volume_rate_ratio": 3})

    def frame(self, t, bid=100, spread=.1, lag=0):
        self.p.frame("S", t+lag, (t, bid, bid+spread), False, True)

    def enter(self, **kw):
        self.frame(98)
        self.frame(99)
        self.p.signal(dict(self.c, **kw))
        self.frame(101)

    def test_long_target(self):
        self.enter()
        self.frame(102, 102)
        x, = self.log
        self.assertEqual(x["reason"], "target")
        self.assertAlmostEqual(x["net_pct"], 100*(102*.9995*.9972/(100.1*1.0005)-1))

    def test_short_stop(self):
        self.enter(direction="DOWN", change_pct=-1)
        self.frame(102, 101)
        x, = self.log
        self.assertEqual(x["reason"], "stop")
        self.assertAlmostEqual(x["net_pct"], 100*(.9972-101.1*1.0005/99.95))

    def test_timeout(self):
        self.enter()
        for t in range(111,402,10):
            self.frame(t)
        self.assertEqual(self.log[0]["reason"], "timeout")

    def test_censor(self):
        self.enter()
        self.frame(132, 104)
        self.assertIsNone(self.log[0]["net_pct"])
        self.assertIsNone(self.p.close()["strategy"]["mean_net_pct"])

    def test_filters(self):
        self.enter(volume_confirmed=False)
        self.assertFalse(self.p.strategy.active)
        self.p.signal(self.c)
        self.frame(102, spread=.4)
        self.frame(103, lag=6)
        self.frame(116)
        self.assertEqual(self.log[0]["status"], "unfilled")

    def test_sparse(self):
        self.p.signal(self.c)
        self.frame(101)
        self.p.reset()
        self.assertEqual(self.log[0]["status"], "unfilled")
