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

    def test_short(self):
        from .reversal import sample

        rows = sample(self.d, set())["fade"]
        self.assertEqual(report(rows, 12)[2], -149.52)

    def test_news_delay(self):
        from .reversal import extra

        self.assertNotIn("headline_up", extra(self.d, {("SBER", self.t + H)}, self.t))
        self.assertEqual(
            extra(self.d, {("SBER", self.t)}, self.t)["headline_up"], "SBER"
        )

    def test_futures(self):
        from .reversal import sample

        self.d["SBERF"] = self.d["SBER"]
        rows = sample(self.d, set())["short_SBERF"]
        self.assertEqual(report(rows, 5)[2], -110.25)

    def test_opening(self):
        from .opening import opening

        t = self.t - H
        for a in self.d.values():
            a[t - 17 * H] = (100, 200000)
            a[t + 5 * H] = (102, 200000)
            a[t + 6 * H] = (103, 200000)
        self.d["SBER"][t] = (98, 200000)
        rows = opening(self.d, set())
        self.d["SBER"][t] = (102, 200000)
        self.assertEqual(
            opening(self.d, set())["gap_short"], [(t, "SBER", 12240, 12120)]
        )
        self.assertEqual(rows["gap_down"], [(t, "SBER", 12120, 12240)])
        self.assertEqual(rows["reclaim"], [(t + H, "SBER", 12240, 12360)])

    def test_forward(self):
        from .forward import observe
        from io import StringIO
        from contextlib import redirect_stdout

        data = {
            s: {t + timedelta(days=3): v for t, v in a.items()}
            for s, a in self.d.items()
        }
        data["GAZPF"] = data["SBER"]
        stream = StringIO()
        with redirect_stdout(stream):
            observe(data, self.t + timedelta(days=3, hours=6))
        self.assertIn("simulated fade 2026-12-21", stream.getvalue())
        self.assertIn("simulated short_GAZPF", stream.getvalue())
