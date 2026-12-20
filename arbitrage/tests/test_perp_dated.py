import unittest
from decimal import Decimal as D
from arbitrage.perp_dated import pairs,spec,economics


class PerpDatedTests(unittest.TestCase):
    def test_aliases(self):
        assets=[dict(symbol=s+"@RTSX",mic="RTSX",type="FUTURES",name=n)
                for s,n in [("SBERF","SBERF"),("SRH7","SBRF-3.27"),("SRM7","SBRF-6.27"),
                            ("SRU7","SBRF-9.27"),("SRZ5","SBRF-12.25"),("X","SBERP-3.27")]]
        self.assertEqual(pairs(assets,2026,12),[("SBERF@RTSX","SRH7@RTSX"),("SBERF@RTSX","SRM7@RTSX")])

    def test_quote_scale(self):
        s=dict(ticker="SBERF",mic="RTSX",type="FUTURES",quote_currency="RUB",
               lot_size={"value":"100"},price_cost=100.00000000000003,
               future_details={"contract_size":{"value":"100"}})
        self.assertEqual(spec("SBERF@RTSX",s,True,1),(100,D(1)))
        s["price_cost"]=1
        with self.assertRaises(ValueError):
            spec("SBERF@RTSX",s,True,1)

    def test_cost_threshold(self):
        r=economics((D(100),D(101)),(D(105),D(106)),100,10)
        self.assertEqual((r["perpetual_contracts"],r["dated_contracts"]),(1,10))
        n=r["directions"]["long_perp_short_dated"]
        self.assertEqual(D(n["break_even_favorable_move_per_share"]),D("2.370"))
        self.assertEqual(D(n["net_by_favorable_move_bps"]["0"]),D("-237"))
        self.assertFalse(r["trade_enabled"])

    def test_funding_opposite_signs(self):
        q=(D(100),D(101)); d=(D(105),D(106))
        base=economics(q,d,100,100)
        funded=economics(q,d,100,100,funding_receipt_per_share=D(".1"))
        for direction,delta in [("long_perp_short_dated",D(10)),("short_perp_long_dated",D(-10))]:
            self.assertEqual(D(funded["directions"][direction]["net_by_favorable_move_bps"]["0"])-D(base["directions"][direction]["net_by_favorable_move_bps"]["0"]),delta)
