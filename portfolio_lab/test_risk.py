from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal as D
import json
import tempfile
import unittest
from pathlib import Path

from .control import planner
from .risk import original, transition
from .test_control import fixture, pack, SOURCE, AT
from .demo import fixture as lab
from .__main__ import run


class Risk(unittest.TestCase):
    def setUp(self):
        self.strategy = self.enterContext(planner(SOURCE))
        self.book = original(self.strategy)
        self.old = self.book.initial(D(100000))
        self.p = fixture(self.strategy)
        self.p["book"]["positions"] = {}
        self.inputs = self.p["verified"]
        self.inputs.update(costs=dict(broker_bps=5,exchange_bps=1,slip_bps=2),dividends=[])
        for r in self.inputs["rows"].values():
            r.update(available_qty=40,multiplier=1)
        self.short = self.inputs["rows"]["GAZP"]
        self.short["loan"] = dict(symbol="GAZP",verified=True,day_count="ACT/365",
            dividends_complete=True, margin_verified=True, margin_ratio=1, **{"from":"2026-12-20T11:59:00+00:00","until":"2026-12-23T00:00:00Z"})
        self.p["market"]["indices"] = {}

    def step(self, seconds=0):
        now = datetime.fromisoformat(AT)+timedelta(seconds=seconds)
        raw = json.loads(pack(self.p).replace(AT.encode(),now.isoformat().encode()))
        from .sessions import digest
        for slot in raw["slots"].values():
            slot["sha256"] = digest(slot["payload"])
        del raw["sha256"]
        raw["sha256"] = digest(raw)
        args = {k:v["payload"] for k,v in raw["slots"].items()}
        inputs = args["verified"]
        before = deepcopy(self.old)
        result = transition(self.strategy,json.dumps(raw).encode(),self.old,inputs)
        direct = self.book.cycle(self.old,args["market"],inputs,args["news"],now,True)
        self.assertEqual(result,direct)
        self.assertEqual(self.old,before)
        self.old = result[0]
        self.p["book"].update(cash=int(D(self.old["cash"])*100),
            fractional_kop=str(D(self.old["cash"])*100 % 1),
            positions={k:p["qty"] for k,p in self.old["positions"].items()})
        return self.old

    def test_partial_costs_and_liability(self):
        b = self.step()
        self.assertEqual(b["positions"]["AFKS"]["qty"],40)
        self.assertEqual(b["positions"]["GAZP"]["qty"],-20)
        self.assertEqual(D(b["slippage"]),D("1.20"))
        self.assertEqual(D(b["equity"]),D(100000)-D("1.20")-D(b["broker"])-D(b["exchange"]))
        self.inputs["dividends"] = [dict(id=k,ticker=k,entitlement_at="2026-12-20T12:00:01+00:00",
            paid_at="2026-12-20T12:00:02+00:00",verified=True,per_share=2) for k in ("GAZP","AFKS")]
        b = self.step(10)
        self.assertEqual(b["dividends"],{"GAZP":"-40","AFKS":"80"})
        self.assertEqual(D(b["borrow"]),D(2000)*D(".1")*10/(365*86400))

        self.inputs["dividends"][0]["per_share"] = 3
        with self.assertRaisesRegex(ValueError,"dividend_revision"):
            self.step(15)

    def test_loan_expiry_and_margin(self):
        self.short["loan"]["margin_verified"] = False
        with self.assertRaisesRegex(ValueError,"loan_locked"):
            self.step()
        self.short["loan"]["margin_verified"] = True
        self.short["loan"]["until"] = "2026-12-20T11:59:59+00:00"
        with self.assertRaisesRegex(ValueError,"loan_duration"):
            self.step()

    def test_lock_and_corporate(self):
        self.short["loan"]["dividends_complete"] = False
        with self.assertRaisesRegex(ValueError,"loan_locked"):
            self.step()
        self.short["loan"]["dividends_complete"] = True
        self.short["events_clear"] = False
        with self.assertRaisesRegex(ValueError,"corporate"):
            self.step()

    def test_sector_and_reversal(self):
        for r in self.inputs["rows"].values():
            r.update(available_qty=1000,borrow_qty=1000)
        self.inputs["rows"]["SBER"]["value_12m"] = 150
        b = self.step()
        self.assertLessEqual(sum(abs(p["qty"]) for p in b["positions"].values()),250)
        self.short.update(cfo=500,fcf=400,value_12m=140)
        self.short["primary"].update(cfo=500,fcf=400)
        b = self.step(5)
        self.assertNotIn("GAZP",b["positions"])

    def test_lab_common_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(2):
                s = lab(i,("AAA","BBB","CCC","DDD"))
                for a in s["assets"].values():
                    a["sector"] = "test"
                rows = run(json.dumps(s).encode(), Path(tmp)/"lab")["models"]
            self.assertIsNone(rows["v2"]["risk_cost"])
            r = rows["control"]["risk_cost"]
            self.assertTrue(r["sector_breach"])
            self.assertEqual(r["gross_kop"],r["net_kop"])
            self.assertEqual(r["unfilled_shares"],70)
            self.assertGreater(r["close_fee_kop"],r["paid_fee_kop"])
