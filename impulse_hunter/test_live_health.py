import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from impulse_hunter.detector import ImpulseDetector
from impulse_hunter.live_health import LiveHealth
from impulse_hunter.live_snapshot import save_snapshot
from impulse_hunter.paper_coordinator import PaperCoordinator
from impulse_hunter.ws_transport import observe
from impulse_hunter.test_ws_transport import Socket

class HealthTest(unittest.TestCase):
    def test_detector_unchanged_gates(self):
        d=ImpulseDetector()
        self.assertEqual(d.update("S",0,0,100,True),[])
        self.assertEqual(d.update("S",0,40,100),[])
        self.assertEqual(d.update("S",0,0,None),[])
        for n in (0,15,30,45,59):
            self.assertEqual(d.update("S",n,n,100),[])
        self.assertEqual(len(d.update("S",60,60,101)),1)
        self.assertEqual(d.update("S",60,60,101),[])
        self.assertEqual(d.update("S",61,61,101),[])
        self.assertEqual(d.update("S",100,100,105),[])
        d.reset()
        c=d.diagnostics(105)["S"]
        self.assertEqual(c["latest_accepted_age_seconds"],5)
        for k,n in {"snapshot":1,"time_rejected":1,"missing_or_invalid_last":1,
                    "nonmonotonic":1,"gap_reset":1,"transport_resets":1,
                    "candidate_emitted":1,"window_60_covered":2,"window_60_threshold":2}.items():
            self.assertEqual(c["counts"][k],n,k)
        self.assertGreater(c["counts"]["window_900_missing_base"],0)

    def test_snapshot_regression_and_missing(self):
        h=LiveHealth()
        h.quote("S",100,None,False)
        h.quote("S",101,0.1,False)
        h.book("S",101,True)
        h.transport({"connections":1,"frames":3,"token":"not captured"},102)
        h.book_reset()
        h.book("S",103,False)
        q=h.snapshot(104,"ws_all",{},["S","T"])
        self.assertEqual(q["stream_counters"],{"connections":1,"frames":3})
        self.assertEqual(q["symbols"]["S"]["last_quote_receive_age_seconds"],3)
        self.assertIsNone(q["symbols"]["S"]["last_usable_book_receive_age_seconds"])
        self.assertEqual(q["symbols"]["T"]["quote_counts"],{})
        self.assertEqual(q["symbols"]["S"]["quote_counts"]["missing_timestamp"],1)
        p=PaperCoordinator(lambda *a,**k:None)
        with tempfile.TemporaryDirectory() as tmp:
            bare=save_snapshot(tmp,"r",p)
            with_diag=save_snapshot(tmp,"r",p,diagnostics=q)
            self.assertNotIn("diagnostics",bare)
            self.assertFalse(with_diag["trade_enabled"])
            self.assertEqual(with_diag["strategy"],bare["strategy"])
            self.assertEqual(json.loads((Path(tmp)/"live-status.json").read_text())["diagnostics"],q)

class StreamHealthTest(unittest.IsolatedAsyncioTestCase):
    async def test_disconnect_counter_exposed(self):
        h=LiveHealth()
        n=0
        def frame(*args):
            nonlocal n
            n+=1
            if n==2: raise asyncio.CancelledError
        async def fast_sleep(seconds): pass
        with patch("impulse_hunter.ws_transport.asyncio.sleep",fast_sleep):
            with self.assertRaises(asyncio.CancelledError):
                await observe(["SBER@MISX"],"fixture",5,frame,lambda:None,
                              connector=lambda *a,**k:Socket(),on_health=h.transport)
        self.assertEqual(h.stream["connections"],2)
        self.assertEqual(h.stream["errors"],1)
        self.assertEqual(h.stream["frames"],1)
