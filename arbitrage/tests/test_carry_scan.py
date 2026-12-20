import unittest
from decimal import Decimal as D
from arbitrage.carry_scan import candidates,specs,scenario,YEAR_MS


def asset(symbol,typ,name=""):
    return dict(symbol=symbol,mic=symbol.split("@")[1],type=typ,name=name)


class CarryScanTests(unittest.TestCase):
    def test_exact_matching_nearest(self):
        assets=[asset("LKOH@MISX","EQUITIES"),asset("LK@MISX","EQUITIES"),
                asset("LKH7@RTSX","FUTURES","LKOH-3.27"),
                asset("LKM7@RTSX","FUTURES","LKOH-6.27"),
                asset("LKZ5@RTSX","FUTURES","LKOH-12.25"),
                asset("XX@RTSX","FUTURES","LKOHX-3.27")]
        self.assertEqual(candidates(assets,2026,12),([("LKOH@MISX","LKH7@RTSX")],1))

    def test_spec_restricts_multiplier(self):
        ss=dict(ticker="LKOH",mic="MISX",type="EQUITIES",quote_currency="RUB",
                lot_size={"value":"1"},price_cost=1.0000000000000002)
        fs=dict(ticker="LKH7",mic="RTSX",type="FUTURES",quote_currency="RUB",
                lot_size={"value":"10"},price_cost=1,
                future_details=dict(contract_size={"value":"10"},expiration_date="2027-03-17T21:00:00Z"))
        self.assertEqual(specs("LKOH@MISX","LKH7@RTSX",ss,fs)[:2],(1,10))
        fs["price_cost"]=100
        with self.assertRaises(ValueError):
            specs("LKOH@MISX","LKH7@RTSX",ss,fs)

    def test_financing_and_hedge(self):
        now=1000
        r=scenario("X@MISX","F@RTSX",3,10,now+int(YEAR_MS),now,
                   (D(99),D(101)),(D(1200),D(1220)))
        self.assertEqual((r["stock_lots"],r["futures_contracts"]),(10,3))
        self.assertEqual(D(r["stock_cash"]),D(3030))
        self.assertEqual(D(r["gross"]),D(510))
        self.assertEqual(D(r["net_by_annual_financing"]["0.10"]),
                         D(r["net_before_carry"])-D(303))
        self.assertFalse(r["trade_enabled"])

    def test_expired_rejected(self):
        with self.assertRaises(ValueError):
            scenario("X","F",1,1,1,1,(D(1),D(2)),(D(3),D(4)))
