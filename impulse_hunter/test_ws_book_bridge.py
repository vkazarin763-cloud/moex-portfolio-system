import unittest
from unittest.mock import Mock
from decimal import Decimal
from impulse_hunter.book_probe import BookProbe
from impulse_hunter.ws_book_bridge import BookBridge

def row(side, price, action, stamp):
    return side, Decimal(price), Decimal("2"), action, "", stamp

class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.probe=BookProbe()
        self.paper=Mock()
        self.bridge=BookBridge({"S":self.probe},self.paper)
    def seed(self,t=100):
        self.bridge.frame("S",True,[row("buy_size","99",0,t),row("sell_size","101",0,t)],t)
    def test_snapshot_delta(self):
        self.seed()
        self.paper.frame.assert_called_with("S",100,None,True,True)
        self.bridge.frame("S",False,[row("buy_size","100",2,101)],101)
        self.paper.frame.assert_called_with("S",101,(101,100.,101.),False,True)
    def test_gap(self):
        self.seed()
        self.seed(131)
        self.paper.frame.assert_any_call("S",131,None,False,False,"receive_gap")
    def test_reset(self):
        self.seed()
        self.bridge.reset()
        self.assertFalse(self.probe.usable())
        self.paper.reset_symbol.assert_called_with("S")
    def test_future(self):
        self.seed()
        self.bridge.frame("S",False,[row("buy_size","100",2,101.05)],101)
        self.paper.frame.assert_called_with("S",101,None,False,True)
    def test_invalid_delta(self):
        self.seed()
        self.bridge.frame("S",False,[row("buy_size","100",3,101)],101)
        self.paper.frame.assert_called_with("S",101,None,False,False,"delta_ambiguous_or_inconsistent")
        self.assertIn("S",self.bridge.quarantined)
        self.bridge.frame("S",False,[row("buy_size","100",2,102)],102)
        self.assertFalse(self.probe.usable())
        self.assertEqual(self.probe.stats["quarantine_delta_ignored"],1)
        self.seed(103)
        self.paper.frame.assert_any_call("S",103,None,False,False,"waiting_delta_ambiguous_or_inconsistent")
        self.assertNotIn("S",self.bridge.quarantined)
        self.assertEqual(self.probe.stats["quarantine_recovered"],1)
        self.bridge.frame("S",False,[row("buy_size","100",2,104)],104)
        self.paper.frame.assert_called_with("S",104,(104,100.,101.),False,True)
    def test_empty_snapshot(self):
        self.bridge.frame("S",True,[],100)
        self.paper.frame.assert_called_with("S",100,None,True,False,"empty_snapshots")

    def test_isolation(self):
        second=BookProbe()
        self.bridge.books["T"]=second
        self.seed()
        self.bridge.frame("T",True,[row("buy_size","49",0,100),row("sell_size","51",0,100)],100)
        self.bridge.frame("S",False,[row("buy_size","100",3,101)],101)
        self.assertIn("S",self.bridge.quarantined)
        self.bridge.frame("T",False,[row("buy_size","50",2,102)],102)
        self.assertTrue(second.usable())
        self.paper.frame.assert_called_with("T",102,(102,50.,51.),False,True)
        self.bridge.reset()
        self.assertEqual(self.bridge.quarantined,set())
        self.assertFalse(second.usable())

    def test_episode_cause_count_once(self):
        from paper_coordinator import PaperCoordinator
        paper = PaperCoordinator(lambda *a, **kw: None)
        self.bridge.paper = paper
        self.seed()
        candidate = dict(symbol="S", direction="up", source_timestamp=100,
                         received_timestamp=100, observed_price=100, window_seconds=60)
        paper.study.signal(candidate)
        self.bridge.frame("S",False,[row("buy_size","100",3,101)],101)
        self.bridge.frame("S",False,[],102)
        paper.study.signal(candidate)
        self.seed(103)
        study = paper.snapshot()["study"]
        for cause in ("delta_ambiguous_or_inconsistent","waiting_delta_ambiguous_or_inconsistent"):
            self.assertEqual(study["counts"]["invalidated_pending_"+cause],1)
            for h in ("60","300","900"):
                self.assertEqual(study["horizons"][h]["book_cause_"+cause],1)
        self.assertEqual(study["active"],0)
