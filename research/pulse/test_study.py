import unittest
from .study import MSK, H, datetime, timedelta, LOTS, bars, replay, picks, report


class Study(unittest.TestCase):
    def setUp(self):
        self.t = t = datetime(2026, 12, 18, 11, tzinfo=MSK)
        self.d = {
            s: {t - timedelta(days=i): (100, 200000) for i in range(1, 6)} for s in LOTS
        }
        for a in self.d.values():
            a.update({t + i * H: (100, 200000) for i in range(-1, 4)})
        self.d["SBER"][t] = (101, 500000)
        self.d["SBER"][t + H] = (102, 200000)
        self.d["SBER"][t + 3 * H] = (103, 200000)

    def test_execution(self):
        rows = replay(self.d, set())[0]["volume"]
        self.assertEqual(rows, [(self.t, "SBER", 12240, 12360)])
        self.assertEqual(report(rows, 10)[2], 95.4)

    def test_delay(self):
        del self.d["SBER"][self.t + H]
        self.assertEqual(picks(self.d, set(), self.t)["pulse"], "SBER")
        self.assertEqual(replay(self.d, set())[0]["volume"], [])

    def test_partial(self):
        self.assertFalse(
            bars([dict(timestamp=self.t.isoformat(), close=100, volume=1)], self.t)
        )
