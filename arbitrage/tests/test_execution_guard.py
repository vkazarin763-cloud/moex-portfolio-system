import tempfile
import unittest
from pathlib import Path
from decimal import Decimal as D
from arbitrage.execution_sim import Leg
from arbitrage.execution_guard import Journal,RiskLimits,entry_gate,monitor


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"state.db"
        self.limits=RiskLimits(D("1000"),D("100"),2000,5000,100)

    def journal(self):
        j=Journal(self.path,"p",Leg("A","buy",10),Leg("B","sell",100),1)
        self.addCleanup(j.close)
        return j

    def reopen(self):
        j=Journal(self.path)
        self.addCleanup(j.close)
        return j

    def gate(self,**kwargs):
        args=dict(available_cash=D("2000"),margin_left=D("400"),
            margin_right=D("400"),snapshot_ms=1000,now_ms=1100,max_age_ms=500,
            inputs_verified=True,kill_switch=False)
        args.update(kwargs)
        return entry_gate(self.limits,**args)

    def test_partial_fill_restored_but_blocked(self):
        j=self.journal()
        a,b=j.apply("start")
        j.apply("event",a.client_id,"partial",4)
        k=self.reopen()
        s=k.snapshot()
        self.assertEqual(s["positions"],{"A":4,"B":0})
        self.assertTrue(s["restart_blocked"])
        with self.assertRaises(RuntimeError):
            k.apply("start")
        with self.assertRaises(RuntimeError):
            j.apply("event",b.client_id,"filled",1)

    def test_idle_writer_fenced(self):
        j=self.journal()
        k=self.reopen()
        self.assertFalse(k.snapshot()["restart_blocked"])
        with self.assertRaises(RuntimeError):
            j.apply("start")
        self.assertEqual(len(k.apply("start")),2)

    def test_terminal_state_replayed(self):
        j=self.journal()
        a,b=j.apply("start")
        j.apply("event",a.client_id,"rejected",0)
        j.apply("event",b.client_id,"rejected",0)
        k=self.reopen()
        self.assertEqual(k.snapshot()["state"],"flat")
        self.assertFalse(k.snapshot()["restart_blocked"])
        with self.assertRaises(RuntimeError):
            k.apply("start")

    def test_halt_event_persisted(self):
        j=self.journal()
        j.apply("start")
        with self.assertRaises(ValueError):
            j.apply("event","unknown","filled",1)
        k=self.reopen()
        self.assertEqual(k.snapshot()["halt_reason"],"unknown_order")
        self.assertTrue(k.snapshot()["restart_blocked"])

    def test_margin_success(self):
        self.assertEqual(self.gate(),"simulation_allowed")

    def test_margin_limit_and_reserve(self):
        self.assertEqual(self.gate(margin_left=D("700")),"insufficient_margin")
        self.assertEqual(self.gate(available_cash=D("850")),"insufficient_margin")

    def test_margin_unverified_or_stale(self):
        self.assertEqual(self.gate(inputs_verified=False),"margin_unverified")
        self.assertEqual(self.gate(now_ms=1600),"margin_stale")
        self.assertEqual(self.gate(now_ms=999),"margin_stale")

    def test_invalid_margin(self):
        with self.assertRaises(ValueError):
            self.gate(margin_left=D("NaN"))

    def test_kill_switch(self):
        self.assertEqual(self.gate(kill_switch=True),"kill_switch")
        self.assertEqual(monitor(self.limits,exposure_units=0,unhedged_since_ms=None,
            batch_since_ms=None,now_ms=1000,kill_switch=True),"stop_new_entries_and_reconcile")

    def test_unhedged_timeout(self):
        args=dict(exposure_units=40,unhedged_since_ms=1000,
            batch_since_ms=900,kill_switch=False)
        self.assertEqual(monitor(self.limits,now_ms=2999,**args),"observe")
        self.assertEqual(monitor(self.limits,now_ms=3000,**args),"cancel_and_reconcile")

    def test_missing_exposure_clock(self):
        self.assertEqual(monitor(self.limits,exposure_units=1,unhedged_since_ms=None,
            batch_since_ms=None,now_ms=1000,kill_switch=False),"reconcile_required")

    def test_batch_timeout(self):
        self.assertEqual(monitor(self.limits,exposure_units=0,unhedged_since_ms=None,
            batch_since_ms=1000,now_ms=6000,kill_switch=False),"cancel_and_reconcile")
