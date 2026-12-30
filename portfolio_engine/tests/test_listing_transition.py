from datetime import timedelta
import unittest

from portfolio_engine.paper.listing import active, reconcile, broker_listing, EUTR_STOP, SMLT_CHANGE
from portfolio_engine.paper.market import checkpoint
from portfolio_engine.tests.test_experimental_paper import gate, quotes, initial, cycle, envelope, ITEM, D


class ListingTests(unittest.TestCase):
    def setUp(self):
        self.items = checkpoint()["identity"]["instruments"]
        self.at = EUTR_STOP + timedelta(hours=12)
        self.listing = dict(observed_at=self.at.isoformat(),status="complete",shares=259,
                            by_level={"1":64,"2":32,"3":163},added=[],removed=["EUTR"],
                            changed_identity_or_listing=["SMLT"],unchanged=258,
                            universe_requires_reconciliation=True)
        self.board = dict(SECID="SMLT",BOARDID="TQBR",ISIN="RU000A0ZZG02",LISTLEVEL=3,LOTSIZE=1)
        self.broker = dict(ticker="SMLT",symbol="SMLT@MISX",isin="RU000A0ZZG02",
                           trade_lot_size="1",lot_match=True)

    def test_calendar_boundaries_and_original_archive(self):
        before=active(self.items,SMLT_CHANGE-timedelta(seconds=1))
        self.assertEqual(before["SMLT"]["listlevel"],1)
        self.assertEqual(active(self.items,SMLT_CHANGE)["SMLT"]["listlevel"],3)
        self.assertIn("EUTR",active(self.items,EUTR_STOP-timedelta(seconds=1)))
        self.assertNotIn("EUTR",active(self.items,EUTR_STOP))
        self.assertEqual(before["SMLT"]["listlevel"],1)
        self.assertEqual(len(self.items),260)

    def test_reconcile_requires_exact_delta(self):
        self.assertTrue(reconcile(self.items,self.listing,self.at,self.at))
        for bad in (dict(status="partial"),dict(added=["TEST"]),dict(removed=[]),
                    dict(changed_identity_or_listing=["SBER"]),dict(unchanged=259),
                    dict(universe_requires_reconciliation=False),dict(by_level={}),
                    dict(observed_at=None),dict(shares=260)):
            with self.subTest(bad=bad):
                self.assertFalse(reconcile(self.items,dict(self.listing,**bad),self.at,self.at))

    def test_clock(self):
        for delta in (-10,86401):
            self.assertFalse(reconcile(self.items,self.listing,self.at,self.at+timedelta(seconds=delta)))
        prior=EUTR_STOP-timedelta(minutes=1)
        old=dict(self.listing,observed_at=prior.isoformat(),shares=260,removed=[],unchanged=259,
                 by_level={"1":64,"2":32,"3":164})
        self.assertTrue(reconcile(self.items,old,prior,prior))
        self.assertFalse(reconcile(self.items,old,prior,EUTR_STOP))

    def test_moex_finam_and_identity_must_agree(self):
        def match(board,broker):
            return broker_listing(self.items,[board],[broker],self.at)[0]
        good=match(self.board,self.broker)
        self.assertTrue(good["listing_observed"])
        self.assertFalse(good["execution_allowed"] or good["nonqualified_confirmed"])
        for bad in (dict(ISIN="wrong"),dict(BOARDID="SMAL"),dict(LISTLEVEL=1),
                    dict(LOTSIZE=10),dict(LOTSIZE=True),dict(SECID="TEST")):
            self.assertFalse(match(dict(self.board,**bad),self.broker)["listing_observed"])
        for bad in (dict(isin="wrong"),dict(lot_match=False),dict(trade_lot_size=None),
                    dict(trade_lot_size="1.5"),dict(symbol="TEST@MISX")):
            self.assertFalse(match(self.board,dict(self.broker,**bad))["listing_observed"])
        with self.assertRaises(ValueError):
            broker_listing(self.items,[self.board,self.board],[self.broker],self.at)

    def test_obsolete_gate_cannot_open_position(self):
        for t,level,reason in (("EUTR",3,"outside_current_listing"),("SMLT",1,"listing_changed")):
            b,actions=cycle(initial(D(100000)),envelope(rows=[gate(ticker=t,listing_level=level)]),
                            envelope(quotes={t:quotes(self.at)["quotes"]["TEST"]}),
                            dict(open=[dict(ITEM,ticker=t)],close=[]),self.at)
            self.assertFalse(b["fills"])
            self.assertIn(reason,actions[0]["blockers"])
