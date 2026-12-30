from datetime import timedelta
from decimal import Decimal as D
import unittest

from portfolio_engine.paper.account_preview import preview
from portfolio_engine.paper.lot_budget import capacity, sectors_by_issuer
from portfolio_engine.tests.test_experimental_paper import (
    gate, quotes, initial, cycle, envelope, NOW, OPEN, CLOSE, WAIT, ITEM)

SECTORS = {"issuer": "GICS-10"}


def size(**changes):
    args = dict(initial=D(10000), equity=D(10000), available=D(10000), sector_used=D(0),
                bid=D("29.99"), ask=D(30), lot=10)
    return capacity(**dict(args, **changes))


def start(nav=10000, **changes):
    return cycle(initial(D(nav)), envelope(rows=[gate(**changes)]), quotes(bid="29.99", ask="30"),
                 OPEN, NOW, sectors=SECTORS)[0]


class SizingTests(unittest.TestCase):
    def test_rounding_and_cash(self):
        self.assertEqual(size(), 3)
        self.assertEqual(size(available=D("2300")), 0)
        self.assertEqual(size(available=D("2300.09")), 1)
        self.assertEqual(size(available=D("2700")), 2)
        self.assertEqual(size(available=D("900")), 0)

    def test_nav_and_sector(self):
        self.assertEqual(size(equity=D(5000)), 1)
        self.assertEqual(size(sector_used=D(1900)), 1)
        self.assertEqual(size(sector_used=D(2500)), 0)
        self.assertEqual(size(depth_shares=29), 2)
        self.assertEqual(size(depth_shares=9), 0)

    def test_invalid_inputs(self):
        for bad in (dict(lot=True), dict(lot=0), dict(lot=1.5), dict(short=True),
                    dict(ask=D("NaN")), dict(bid=D(40)), dict(available=D("Infinity")),
                    dict(sector_used=D(-1)), dict(depth_shares=-1)):
            with self.assertRaises(ValueError):
                size(**bad)

    def test_short_reserve_and_spread(self):
        self.assertEqual(size(available=D(2301)), 1)
        self.assertEqual(size(short=True, short_apr=D(".13"), available=D(2301)), 0)
        b = start(hypothesis="SHORT_RESEARCH",short_model_pass=True)
        self.assertEqual(b["positions"]["TEST"]["qty"], -30)
        self.assertLess(D(b["available_cash"]), D(9100))
        self.assertEqual(b["fills"][0]["lots"], 3)

    def test_no_forced_lot_or_invalid_lot(self):
        self.assertFalse(start(2000)["positions"])
        for bad in (True, "1.5", "NaN"):
            self.assertFalse(start(trade_lot_size=bad)["positions"])

    def test_dynamic_entry_and_close(self):
        self.assertEqual(start(5000)["positions"]["TEST"]["qty"], 10)
        b = start()
        self.assertEqual(b["positions"]["TEST"]["qty"], 30)
        self.assertEqual(D(b["cash"]), D(9100))
        self.assertFalse(b["fills"][0]["execution_allowed"])
        later = NOW + timedelta(seconds=1)
        result,_ = cycle(b,envelope(rows=[gate()]),quotes(later,"31","31.01"),CLOSE,later,sectors=SECTORS)
        self.assertFalse(result["positions"])
        self.assertEqual(result["fills"][-1]["qty"], -30)
        self.assertEqual(D(result["equity"]),D("10027.39"))
        with self.assertRaises(ValueError):
            cycle(b,envelope(rows=[]),quotes(later),WAIT,later)

    def test_sequential_entries_and_no_reuse(self):
        names = list("ABCDEFGHIJK")
        rows=[gate(ticker=t,issuer_key=t) for t in names]
        market=envelope(quotes={t:quotes(bid="29.99",ask="30")["quotes"]["TEST"] for t in names})
        choice=dict(open=[dict(ITEM,ticker=t) for t in names],close=[])
        def run(sectors):
            return cycle(initial(D(10000)),envelope(rows=rows),market,choice,NOW,sectors=sectors)[0]
        self.assertFalse(run({})["positions"])
        b=run({t:"GICS-10" for t in names})
        self.assertEqual([f["lots"] for f in b["fills"]], [3,3,2])
        b=run({t:t for t in names})
        self.assertGreaterEqual(D(b["available_cash"]),D(b["equity"])*D(".2"))
        self.assertEqual(len(b["positions"]),9)

    def test_stale_mark_blocks_new_exposure(self):
        b = start()
        later = NOW + timedelta(minutes=5)
        q=envelope(quotes={"B":quotes(later)["quotes"]["TEST"]})
        result,actions=cycle(b,envelope(rows=[gate(ticker="B",issuer_key="B")]),q,
                             dict(open=[dict(ITEM,ticker="B")],close=[]),later,
                             sectors=dict(SECTORS,B="GICS-20"))
        self.assertEqual(result["fills"], b["fills"])
        self.assertIn("incomplete_current_nav",actions[0]["blockers"])

    def test_sector_link(self):
        row = dict(issuer_key="issuer",gics=10)
        self.assertEqual(sectors_by_issuer(envelope(rows=[row])),SECTORS)
        with self.assertRaises(ValueError):
            sectors_by_issuer(envelope(rows=[row,row]))


class PreviewTests(unittest.TestCase):
    def setUp(self):
        def rub(value):
            return dict(currency="RUB",amount=value)
        stamp = NOW.isoformat()
        self.book = dict(status="ACCOUNT_ACTIVE",type="UNION",equity=rub(10000),cash=[rub(10000)],
                         portfolio_mc=dict(initial_margin=rub(0),maintenance_margin=rub(0),available_cash=rub(10000)))
        self.account = dict(meta=dict(as_of=stamp),items=[self.book])
        self.orders = dict(meta=dict(as_of=stamp,total=0,has_more=False),rows=[])
        self.market = dict(meta=dict(is_delayed=False),items=[
            dict(symbol="TEST@MISX",instrument=dict(exchange="MISX",currency="RUB",category="Акции",lot_size=10),
                 quote=dict(as_of=stamp,bid=29.99,ask=30))])

    def check(self, now=NOW):
        result=preview(self.account,self.orders,self.market,{"TEST@MISX":"LONG"},now)
        self.assertFalse(result["trading_enabled"])
        return result

    def test_indicative_only(self):
        self.assertEqual(self.check()["counts"]["multiple"],1)
        self.assertFalse(self.check()["positions_field_present"])
        self.market["items"][0]["quote"]["as_of"]=(NOW-timedelta(seconds=31)).isoformat()
        self.assertEqual(self.check()["counts"]["unavailable"],1)

    def test_broker_gates(self):
        self.assertEqual(self.check(NOW+timedelta(seconds=31))["status"],"blocked")
        self.orders["rows"]=[[]]
        self.assertEqual(self.check()["status"],"blocked")
        self.orders["rows"]=[]
        self.book["positions"]=[{}]
        self.assertEqual(self.check()["status"],"blocked")
        self.book["positions"]=[]
        self.book["cash"][0]["amount"]=5000
        self.assertEqual(self.check()["status"],"blocked")
