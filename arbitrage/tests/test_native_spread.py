import unittest
from decimal import Decimal as D
from arbitrage.native_spread import triples,compare,signed_book


class NativeSpreadTests(unittest.TestCase):
    def test_exact_three_instruments(self):
        assets=[dict(symbol=s,mic=s.split("@")[1],type=t,name=n) for s,t,n in [
            ("LKOH@MISX","EQUITIES","LKOH"),
            ("LKH7@RTSX","FUTURES","LKOH-3.27"),
            ("LKM7@RTSX","FUTURES","LKOH-6.27"),
            ("LKH7LKM7@RTSX","SPREADS","LKOH-3.27-6.27")]]
        self.assertEqual(triples(assets,2026,12),([("LKOH","LKH7@RTSX","LKM7@RTSX","LKH7LKM7@RTSX")],1,1))
        assets[-1]["name"]="WRONG"
        self.assertEqual(triples(assets,2026,12)[0],[])

    def test_negative_spread(self):
        r=compare((D(100),D(101)),(D(90),D(91)),(D(-12),D(-11)))
        self.assertEqual(r["synthetic_bid"],D(-11))
        self.assertEqual(r["synthetic_ask"],D(-9))
        self.assertFalse(r["positive_raw_gap"])

    def test_gap_not_trade(self):
        r=compare((D(100),D(101)),(D(90),D(91)),(D(-14),D(-13)))
        self.assertEqual(r["buy_native_gross_points"],D(2))
        self.assertTrue(r["positive_raw_gap"])
        self.assertFalse(r["trade_enabled"])

    def test_signed_book(self):
        def row(p,side):
            return {"price":{"value":p},side:{"value":"1"},
                    "timestamp":"2026-12-20T12:00:00Z","action":"ACTION_UPDATE"}
        p={"symbol":"X@RTSX","orderbook":{"rows":[row("-2","buy_size"),row("0","sell_size")]}}
        self.assertEqual(signed_book("X@RTSX",p,signed=True)[:2],(D(-2),D(0)))
        with self.assertRaises(ValueError):
            signed_book("X@RTSX",p)

    def test_crossed_rejected(self):
        with self.assertRaises(ValueError):
            compare((D(100),D(101)),(D(90),D(91)),(D(-9),D(-10)))
