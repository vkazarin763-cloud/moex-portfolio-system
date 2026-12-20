import unittest
from decimal import Decimal as D
from dataclasses import replace
from arbitrage.pricing import Book, Instrument
from arbitrage.statistical import OnlineSpread


class StatisticalTests(unittest.TestCase):
    def setUp(self):
        self.left = Instrument("LEFT", "RUB", 1, D("1"), D("1"))
        self.right = Instrument("RIGHT", "RUB", 10, D("1"), D("1"))
        self.engine = OnlineSpread(self.left, self.right, window=5,
            min_samples=3, sample_interval_ms=1000, max_gap_ms=5000,
            max_age_ms=100, max_skew_ms=20, entry_z=D("2"),
            min_std=D(".01"), min_net_cash=D("1"))

    def sample(self, t, spread, *, cost="2", left_qty=100, right_qty=10,
               right_stamp=None):
        left = Book("LEFT", D("99.9"), D("100.1"), left_qty, left_qty, t)
        mid = (D("100") + D(spread))*10
        right = Book("RIGHT", mid-D("1"), mid+D("1"), right_qty, right_qty,
                     t if right_stamp is None else right_stamp)
        return self.engine.observe(left, right, now_ms=t,
                    narrowing_cost=D(cost), widening_cost=D(cost))

    def warmup(self):
        for t, s in [(1000,"1"), (2000,"2"), (3000,"3")]:
            self.assertEqual(self.sample(t,s).reason,"warmup")

    def test_no_lookahead_and_narrowing(self):
        self.warmup()
        r = self.sample(4000,"6")
        self.assertEqual(r.prior_mean,D("2"))
        self.assertEqual(r.prior_std,D("1"))
        self.assertEqual(r.zscore,D("4"))
        self.assertEqual(r.candidate,"long_left_short_right")
        self.assertEqual(r.net_scenario_per_bundle,D("36"))

    def test_widening(self):
        self.warmup()
        r = self.sample(4000,"-2")
        self.assertEqual(r.candidate,"short_left_long_right")
        self.assertEqual(r.net_scenario_per_bundle,D("36"))

    def test_cost_filter(self):
        self.warmup()
        r = self.sample(4000,"6",cost="40")
        self.assertIsNone(r.candidate)
        self.assertEqual(r.reason,"insufficient_net")

    def test_depth_filter(self):
        self.warmup()
        r = self.sample(4000,"6",left_qty=9)
        self.assertIsNone(r.candidate)
        self.assertEqual(r.reason,"insufficient_liquidity")

    def test_gap_resets(self):
        self.warmup()
        self.assertEqual(self.sample(9000,"6").reason,"warmup")
        self.assertEqual(len(self.engine.window),1)

    def test_stale_resets(self):
        self.warmup()
        with self.assertRaises(ValueError):
            self.sample(4000,"6",right_stamp=3000)
        self.assertEqual(len(self.engine.window),0)

    def test_skew_resets(self):
        self.warmup()
        with self.assertRaises(ValueError):
            self.sample(4000,"6",right_stamp=3950)
        self.assertEqual(len(self.engine.window),0)

    def test_interval(self):
        self.warmup()
        self.assertIsNone(self.sample(3500,"99"))
        self.assertEqual(self.sample(4000,"6").prior_mean,D("2"))

    def test_low_variance(self):
        for t in (1000,2000,3000):
            self.sample(t,"2")
        self.assertEqual(self.sample(4000,"6").reason,"low_variance")

    def test_negative_cost_rejected(self):
        with self.assertRaises(ValueError):
            self.sample(1000,"1",cost="-1")

    def test_inside_threshold(self):
        self.warmup()
        self.assertEqual(self.sample(4000,"2").reason,"inside_threshold")

    def test_window_bounded(self):
        for t in range(1000,11000,1000):
            self.sample(t,"2")
        self.assertEqual(len(self.engine.window),5)
