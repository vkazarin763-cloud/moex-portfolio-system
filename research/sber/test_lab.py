import unittest
from tempfile import TemporaryDirectory
from research.sber.lab import TODAY, timedelta, Path, run, paper, json


def bars(prices, vol=1000000):
    return [
        (str(TODAY - timedelta(days=len(prices) - i)), p, vol, p, vol)
        for i, p in enumerate(prices)
    ]


class Checks(unittest.TestCase):
    def test_delay_cost_lots(self):
        rows = bars([100] * 252 + [101, 102, 90, 91])
        s, l = run(rows, "", "9999", "breakout")
        self.assertEqual([x[1] for x in l], [120, 0, -120])
        self.assertEqual(s["costs"], 23.16)
        self.assertEqual(l[-1][5], 48656.84)

    def test_volume(self):
        self.assertEqual(
            run(bars([100] * 252 + [101, 102], 100), "", "9999", "breakout")[0][
                "fills"
            ],
            0,
        )

    def test_halt(self):
        s, l = run(
            bars([100] * 252 + [101, 102, 30, 31, 110, 111]), "", "9999", "breakout"
        )
        self.assertTrue(s["halted"])
        self.assertEqual(s["fills"], 2)

    def test_paper(self):
        rows = bars([100] * 252 + [101, 102])
        with TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            paper(rows[:-1], path)
            paper(rows, path)
            saved = path.read_text()
            paper(rows, path)
            self.assertEqual(path.read_text(), saved)
            self.assertEqual(len(json.loads(saved)["ledger"]), 1)
            with self.assertRaises(ValueError):
                paper(rows[:-1], path)
