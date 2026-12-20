import unittest
from arbitrage.execution_sim import Leg,PairLifecycle


def pair(**kwargs):
    return PairLifecycle("p1",Leg("A","buy",10),Leg("B","sell",100),1,**kwargs)


class ExecutionSimulatorTests(unittest.TestCase):
    def test_matched_lots_and_normal_exit(self):
        p=pair()
        a,b=p.start()
        self.assertEqual((a.lots,b.lots),(10,1))
        p.event(a.client_id,"filled",10)
        self.assertEqual(p.exposure_units(),100)
        p.event(b.client_id,"filled",1)
        self.assertEqual(p.state,"hedged")
        self.assertEqual(p.exposure_units(),0)
        x,y=p.exit()
        self.assertEqual((x.side,y.side),("sell","buy"))
        p.event(y.client_id,"filled",1)
        p.event(x.client_id,"filled",10)
        self.assertEqual(p.state,"flat")
        self.assertEqual(p.positions,{"A":0,"B":0})

    def test_partial_and_rejected_leg(self):
        p=pair()
        a,b=p.start()
        p.event(a.client_id,"partial",4)
        p.event(b.client_id,"rejected",0)
        self.assertEqual(p.abort(),(a.client_id,))
        with self.assertRaises(RuntimeError):
            p.recover()
        p.event(a.client_id,"cancelled",5)
        self.assertEqual(p.state,"recovery_required")
        x,=p.recover()
        self.assertEqual((x.symbol,x.side,x.lots),("A","sell",5))
        p.event(x.client_id,"filled",5)
        self.assertEqual(p.state,"flat")

    def test_both_fill_during_cancel(self):
        p=pair()
        a,b=p.start()
        p.abort()
        p.event(a.client_id,"filled",10)
        p.event(b.client_id,"filled",1)
        self.assertEqual(p.state,"recovery_required")
        x,y=p.recover()
        self.assertEqual((x.lots,y.lots),(10,1))

    def test_duplicate_fill_is_idempotent(self):
        p=pair()
        a,b=p.start()
        p.event(a.client_id,"partial",3)
        p.event(a.client_id,"partial",3)
        self.assertEqual(p.positions["A"],3)

    def test_changed_terminal_requires_reconciliation(self):
        p=pair()
        a,b=p.start()
        p.event(a.client_id,"cancelled",3)
        with self.assertRaises(ValueError):
            p.event(a.client_id,"cancelled",4)
        self.assertEqual(p.state,"reconcile_required")
        with self.assertRaises(RuntimeError):
            p.recover()

    def test_unknown_order_halts(self):
        p=pair()
        p.start()
        with self.assertRaises(ValueError):
            p.event("unknown","filled",1)
        self.assertEqual(p.state,"reconcile_required")

    def test_recovery_limit(self):
        p=pair(max_recovery_rounds=1)
        a,b=p.start()
        p.event(a.client_id,"filled",10)
        p.event(b.client_id,"rejected",0)
        x,=p.recover()
        p.event(x.client_id,"cancelled",3)
        self.assertEqual(p.positions["A"],7)
        self.assertEqual(p.recover(),())
        self.assertEqual(p.state,"reconcile_required")
        self.assertEqual(p.halt_reason,"recovery_limit")

    def test_both_rejected_flat(self):
        p=pair()
        a,b=p.start()
        p.event(a.client_id,"rejected",0)
        p.event(b.client_id,"rejected",0)
        self.assertEqual(p.state,"flat")

    def test_invalid_fill_halts(self):
        p=pair()
        a,b=p.start()
        with self.assertRaises(ValueError):
            p.event(a.client_id,"filled",11)
        self.assertEqual(p.state,"reconcile_required")

    def test_snapshot_never_enables_trading(self):
        p=pair()
        p.start()
        self.assertFalse(p.snapshot()["trade_enabled"])
