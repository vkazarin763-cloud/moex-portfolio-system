from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import unittest

from portfolio_engine.paper.book import initial
from portfolio_engine.paper.experimental import cycle, validate_selection

NOW=datetime(2026,12,22,10,0,tzinfo=timezone.utc)

def envelope(**kwargs):
    return dict(research_only=True,trading_enabled=False,**kwargs)

def gate(**changes):
    return dict(dict(ticker="TEST",issuer_key="issuer",hypothesis="LONG_RESEARCH",
                broker_direction_pass=True,broker_identity_pass=True,listing_pass=True,
                paper_research_allowed=True,trade_lot_size="10",execution_allowed=False),**changes)

def quotes(now=NOW,bid="99.9",ask="100"):
    return envelope(quotes={"TEST":dict(timestamp=now.isoformat(),bid=bid,ask=ask)})

ITEM=dict(ticker="TEST",reason="Условная гипотеза",risk="Период данных не подтвержден")
OPEN=dict(open=[ITEM],close=[])
CLOSE=dict(open=[],close=[ITEM])
WAIT=dict(open=[],close=[])

class PilotTests(unittest.TestCase):
    def run_cycle(self,prev=None,g=None,q=None,choice=None,now=NOW):
        return cycle(prev if prev is not None else initial(D("100000")),
                     envelope(rows=[g if g is not None else gate()]),
                     q if q is not None else quotes(),
                     choice if choice is not None else OPEN,now)[0]

    def test_one_lot_cash_and_bid_mark(self):
        b=self.run_cycle()
        self.assertEqual(b["positions"]["TEST"]["qty"],10)
        self.assertEqual(D(b["cash"]),D("99000"))
        self.assertEqual(D(b["equity"]),D("99999"))
        self.assertEqual(D(b["unrealized"]),D("-1"))
        self.assertTrue(b["valuation_complete"])
        self.assertFalse(b["fills"][0]["execution_allowed"])

    def test_no_fresh_quote_or_failed_gate(self):
        for g,q in ((gate(),quotes(NOW-timedelta(seconds=121))),
                    (gate(broker_direction_pass=False),quotes()),
                    (gate(listing_pass=False),quotes()),
                    (gate(paper_research_allowed=False),quotes()),
                    (gate(hypothesis="SHORT_RESEARCH"),quotes()),
                    (gate(trade_lot_size="1000"),quotes())):
            with self.subTest(g=g,q=q):
                self.assertFalse(self.run_cycle(g=g,q=q)["positions"])

    def test_stale_mark_no_duplicate(self):
        b=self.run_cycle()
        next_book=self.run_cycle(prev=b,q=envelope(quotes={}),now=NOW+timedelta(minutes=3))
        self.assertEqual(len(next_book["fills"]),1)
        self.assertEqual(next_book["equity"],b["equity"])
        self.assertFalse(next_book["valuation_complete"])
        self.assertEqual(next_book["stale_marks"],["TEST"])

    def test_close_at_bid_with_fee_without_short_permission(self):
        b=self.run_cycle()
        later=NOW+timedelta(minutes=1)
        result=self.run_cycle(prev=b,g=gate(hypothesis="SHORT_RESEARCH",broker_direction_pass=False),
                              q=quotes(later,"110","110.1"),choice=CLOSE,now=later)
        self.assertFalse(result["positions"])
        self.assertEqual(D(result["broker"]),D("3.08"))
        self.assertEqual(D(result["equity"]),D("100096.92"))
        self.assertEqual(D(result["net_realized"]),D("96.92"))

    def test_invalid_selection_and_real_flag(self):
        batch=[dict(ticker="TEST",open_candidate=False,held=False)]
        with self.assertRaises(ValueError):
            validate_selection(OPEN,batch)
        with self.assertRaises(ValueError):
            cycle(initial(D("100000")),dict(research_only=True,trading_enabled=True,rows=[]),
                  quotes(),WAIT,NOW)

if __name__=="__main__":
    unittest.main()
