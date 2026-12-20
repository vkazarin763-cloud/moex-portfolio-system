import unittest
from decimal import Decimal as D
from arbitrage.expanded_research import discover,validated,SHORTLIST


def asset(symbol,name):
    return dict(symbol=symbol+"@RTSX",name=name,mic="RTSX",type="FUTURES")


def dated(symbol,size,expiry):
    return dict(ticker=symbol.split("@")[0],mic="RTSX",type="FUTURES",
        quote_currency="RUB",lot_size=str(size),price_cost="1",
        future_details=dict(contract_size=str(size),expiration_date=expiry))


class ExpandedTests(unittest.TestCase):
    def test_shortlist_and_aliases(self):
        r=discover([asset("SBERF","SBERF"),asset("SRH7","SBRF-3.27"),
            asset("SRM7","SBRF-6.27"),asset("LKH7","LKOH-3.27"),
            asset("LKZ5","LKOH-12.25"),asset("XX","SBERP-3.27")],2026,12)
        self.assertEqual(tuple(r),SHORTLIST)
        self.assertEqual(r["SBER"],dict(perpetual="SBERF@RTSX",dated=["SRH7@RTSX","SRM7@RTSX"]))
        self.assertEqual(r["LKOH"]["dated"],["LKH7@RTSX"])

    def test_ambiguous_expiry_skipped(self):
        r=discover([asset("A","VTBR-3.27"),asset("B","VTBR-3.27"),
            asset("C","VTBR-6.27")],2026,12)
        self.assertEqual(r["VTBR"]["dated"],["C@RTSX"])

    def test_expired_contract_falls_back(self):
        symbols=["A@RTSX","B@RTSX","C@RTSX"]
        data={s:dated(s,n,t) for s,n,t in zip(symbols,(10,10,20),
            ("2025-12-01T00:00:00Z","2027-03-01T00:00:00Z","2027-06-01T00:00:00Z"))}
        selected,pairs,units,rejected=validated(dict(perpetual=None,dated=symbols),
            data.__getitem__,1797724800000)
        self.assertEqual(selected,symbols[1:])
        self.assertEqual(units,{"B/C":20})
        self.assertEqual(pairs[0].right_scale,D(".05"))
        self.assertEqual(rejected[0]["symbol"],symbols[0])

    def test_missing_data_fail_closed(self):
        selected,pairs,units,rejected=validated(dict(perpetual=None,dated=["A@RTSX"]),
            {}.__getitem__,1797724800000)
        self.assertEqual((selected,pairs,units),([],[],{}))
        self.assertEqual(len(rejected),1)
