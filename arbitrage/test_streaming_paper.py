import unittest
from arbitrage.forward_paper import simulate
from arbitrage.streaming_paper import StreamingModel


def row(t, spread=1, depth=100, epoch=1):
    return dict(status="strict_source_filter", observed_at_ms=t,
                source_book_ms=[t,t], quantity_verified=False,
                exchange_freshness_verified=False, left_bid="100",
                left_ask="100.01", right_bid=str(100+spread),
                right_ask=str(100.01+spread), depth=[depth]*4,
                epoch=[epoch]*3)


def baseline():
    return [row(10000+i*1000, 1+(i%2)*.1) for i in range(12)]


class StreamingTests(unittest.TestCase):
    def compare(self, rows):
        model = StreamingModel(100)
        for r in rows:
            model.feed(r)
        self.assertEqual(model.result(), simulate(rows, 100))
        return model.result()

    def test_empty(self):
        self.compare([])

    def test_thin(self):
        result = self.compare([row(10000+i*1000, depth=1) for i in range(20)])
        self.assertEqual(result["counts"]["thin"], 20)

    def test_trade(self):
        result = self.compare(baseline()+[row(22000,5),row(23000,5),
                                         row(24000,.5),row(25000,.5)])
        self.assertTrue(result["tickets"])
        self.assertEqual(result["tickets"][0]["state"], "closed")

    def test_gap(self):
        result = self.compare(baseline()+[row(22000,5),row(23000,5),row(31000)])
        self.assertEqual(result["tickets"][0]["reason"], "gap")

    def test_epoch(self):
        result = self.compare(baseline()+[row(22000,5),row(23000,5),row(24000,epoch=2)])
        self.assertEqual(result["tickets"][0]["reason"], "gap")

    def test_failed_exit(self):
        result = self.compare(baseline()+[row(22000,5),row(23000,5),
                                         row(24000,.5),row(25000,.5,depth=1),row(26000)])
        self.assertEqual(result["tickets"][0]["reason"], "exit_liquidity_or_delay")

    def test_subsecond(self):
        self.compare([row(10000+i*250) for i in range(100)])

    def test_regression(self):
        model = StreamingModel(100)
        model.feed(row(10000))
        with self.assertRaises(ValueError):
            model.feed(row(9999))


if __name__ == "__main__":
    unittest.main()
