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

    def test_partial_volume_to_position(self):
        from market_state import MarketState
        from detector import ImpulseDetector

        state, detector = MarketState(), ImpulseDetector()
        for t in range(0, 121, 10):
            volume = t + 2*max(0, t-60)
            state.update("S", t, t, {"volume": volume})
            self.assertFalse(detector.update("S", t, t, None))
            if t < 120:
                self.assertFalse(detector.update("S", t, t, 100))
        self.frame(117)
        self.frame(119)
        event, = detector.update("S", 120, 120, 101)
        volume = state.volume_feature("S", 120, 120)
        event.update(volume_feature=volume, volume_confirmed=volume["volume_accelerated"])
        self.p.signal(event)
        self.frame(121, 101)
        self.frame(122, 103)
        self.assertEqual(self.p.close()["strategy"]["closed"], 1)
        self.assertEqual(self.log[0]["volume"]["volume_rate_ratio"], 3)

    def test_late_signal(self):
        self.p.strategy.end = 400
        self.enter()
        self.assertEqual(self.p.strategy.counts["too_late"], 1)
        self.assertFalse(self.p.strategy.active)

    def test_snapshot_and_duplicate(self):
        self.frame(98)
        self.frame(99)
        self.p.signal(self.c)
        self.p.frame("S", 101, (101, 100, 100.1), True, True)
        self.assertNotIn("entry", self.p.strategy.active["S"])
        self.frame(102)
        self.frame(102, 110)
        self.assertEqual(self.p.close()["strategy"]["counts"]["censored"], 1)

    def test_empty_snapshot_invalidates_without_fill(self):
        from book_probe import BookProbe, dec
        probe = BookProbe()
        rows = [(side, dec(price), dec("1"), 3, "", 101)
                for side, price in (("buy_size", "100"), ("sell_size", "100.1"))]
        probe.frame(rows, True, 101)
        self.assertTrue(probe.usable())
        self.enter()
        result = probe.frame([], True, 102)
        self.p.frame("S", 102, result, True, probe.usable())
        self.assertEqual(self.log[0]["status"], "censored")
        self.assertEqual(probe.stats["empty_snapshots"], 1)
        self.assertIsNone(probe.frame(rows, False, 103))
        self.assertFalse(probe.usable())
