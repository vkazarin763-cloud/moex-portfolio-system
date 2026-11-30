import unittest
from scripts.m1_dynamic_universe import validate_candles

class UniverseTests(unittest.TestCase):
    def row(self, day="2026-11-30"):
        return {"begin":day,"open":10,"high":12,"low":9,"close":11,"volume":100}
    def test_valid_series(self):
        ok,reason,avg,turnover,last=validate_candles([self.row()])
        self.assertTrue(ok); self.assertEqual(avg,100); self.assertEqual(turnover,1100); self.assertEqual(last,"2026-11-30")
    def test_reject_bad_range(self):
        r=self.row(); r["low"]=13
        self.assertFalse(validate_candles([r])[0])
    def test_reject_duplicate_dates(self):
        self.assertFalse(validate_candles([self.row(),self.row()])[0])
    def test_reject_stale(self):
        self.assertFalse(validate_candles([self.row("2020-01-01")])[0])
