import unittest
from decimal import Decimal as D
from arbitrage.live_basis import PAIRS
from arbitrage.confirmed_basis import confirmed_basis


class ConfirmedBasisTests(unittest.TestCase):
    def setUp(self):
        self.pair = PAIRS[3]
        self.top = ((D("314"),D("315"),D(20),D(30)),
                    (D("31700"),D("31720"),D(2),D(3)))
        self.args = dict(before=self.top,after=self.top,rest=self.top,
                         revisions_before=(2,3),revisions_after=(2,3),
                         intervals=((10000,11000),(10100,11100)),
                         source_ms=(100,200))

    def observe(self, **changes):
        return confirmed_basis(self.pair,**dict(self.args,**changes))

    def test_old_source_not_replaced(self):
        r=self.observe()
        self.assertEqual(r["status"],"consistent_only")
        self.assertEqual(r["source_book_ms"],(100,200))
        self.assertEqual(r["observed_at_ms"],11100)
        self.assertEqual(D(r["narrowing_basis"]),D(2))
        self.assertFalse(r["exchange_freshness_verified"])

    def test_changed_and_reverted(self):
        self.assertEqual(self.observe(revisions_after=(4,3))["status"],"ws_top_changed")

    def test_rest_mismatch(self):
        self.assertEqual(self.observe(rest=(self.top[0],self.top[0]))["status"],"rest_mismatch")

    def test_nonoverlap(self):
        self.assertEqual(self.observe(intervals=((10000,10500),(10600,11100)))["status"],"nonoverlapping_requests")

    def test_slow(self):
        self.assertEqual(self.observe(intervals=((10000,13000),(10100,11100)))["status"],"slow_rest")

    def test_missing(self):
        self.assertEqual(self.observe(before=(None,self.top[1]))["status"],"missing_book")

    def test_future_source(self):
        self.assertEqual(self.observe(source_ms=(12000,200))["status"],"invalid_source_time")
