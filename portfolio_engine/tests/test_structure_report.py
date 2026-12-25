from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portfolio_engine.paper.structure_report import allocate, audit, run

TS="2026-12-25T15:00:00+00:00"


def sample():
    p={"research_only":True,"trading_enabled":False,"observed_at":TS,
       "book":{"equity":"1000","cash":"850","valuation_complete":True,"stale_marks":[],
              "positions":{"L":{"qty":10,"mark":"20","mark_fresh":True,"issuer":"I1"},
                           "S":{"qty":-5,"mark":"10","mark_fresh":True,"issuer":"I2"}}}}
    r={"research_only":True,"trading_enabled":False,"source_observed_at":TS,
       "costs":{"cost_adjusted_equity":"990","additional_exchange":"10","additional_broker":"0",
                "sell_broker_pct":".28","buy_broker_pct":"0","exchange_taker_pct_each_side":".03"}}
    l={"research_only":True,"trading_enabled":False,"paper_observed_at":TS,
       "rows":[{"issuer":"I1","route_candidate":"G","tickers":["L"],"gross_mark_rub":"200"},
               {"issuer":"I2","route_candidate":"H","tickers":["S"],"gross_mark_rub":"50"}]}
    return p,l,r


def panel():
    end=date(2026,12,24)
    sessions=[(end-timedelta(days=70-i)).isoformat() for i in range(71)]
    rows={}
    for t,mult in (("L",D(2)),("S",D(3))):
        vals=[str(mult*D(100+i+(i%3)*2)) for i in range(71)]
        digest=hashlib.sha256(json.dumps({"sessions":sessions,"prices":vals},separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
        rows[t]={"symbol":t+"@MISX","prices":vals,"source_url":"https://example.invalid/provenance",
                 "source_sha256":"a"*64,"panel_sha256":digest}
    return {"research_only":True,"trading_enabled":False,"paper_observed_at":TS,
            "frequency":"D1","price_basis":"total_return_adjusted_RUB","sessions":sessions,
            "session_calendar_source":"https://example.invalid/calendar","series":rows}


class StructureTest(unittest.TestCase):
    def test_signed_gross_fixed_and_caps_infeasible(self):
        p,l,r=sample()
        before=deepcopy((p,l,r))
        a=audit(p,l,r)
        self.assertEqual((p,l,r),before)
        for k in ("current","equal_issuer","equal_group"):
            x=a["structures"][k]
            self.assertEqual((x["gross_rub"],x["long_rub"],x["short_rub"],x["net_rub"]),("250.00","200.00","50.00","150.00"))
            self.assertEqual(x["market_uniform_20pct_down"]["delta_rub"],"-30.00")
            self.assertEqual(x["long_short_adverse_20pct"]["delta_rub"],"-50.00")
        self.assertEqual(a["structures"]["capped"]["status"],"blocked")
        self.assertEqual(a["correlation"]["status"],"blocked_no_price_panel")

    def test_cap_allocation_direction_constraints(self):
        pos={}
        for sign,n in ((1,12),(-1,6)):
            for j in range(n):
                t=f"T{sign}_{j}"
                pos[t]=(t,"G"+str(j%4),sign,D(100 if j==0 else 10))
        for mode in ("equal_issuer","equal_group","capped"):
            out=allocate(pos,mode)
            for sign in (-1,1):
                subset={t:p for t,p in pos.items() if p[2]==sign}
                total=sum(p[3] for p in subset.values())
                self.assertAlmostEqual(sum(out[t] for t in subset),total)
                if mode=="capped":
                    cap=D(".12") if sign>0 else D(".25")
                    self.assertTrue(all(out[t]<=total*cap+D(".00000001") for t in subset))
                    for g in {p[1] for p in subset.values()}:
                        self.assertLessEqual(sum(out[t] for t,p in subset.items() if p[1]==g),total*D(".35")+D(".00000001"))
            self.assertEqual(set(out),set(pos))

    def test_same_issuer_multiple_classes_preserve_class_ratio(self):
        p={"A":("I1","G1",1,D(90)),"B":("I1","G1",1,D(10)),"C":("I2","G2",1,D(100))}
        a=allocate(p,"equal_issuer")
        self.assertEqual(a["A"]/a["B"],D(9))
        self.assertEqual(a["A"]+a["B"],a["C"])

    def test_reconciliation_guard(self):
        for kind in ("live","issuer","gross","equity","stale_ledger","duplicate"):
            p,l,r=sample()
            if kind=="live":r["trading_enabled"]=True
            elif kind=="issuer":l["rows"][0]["issuer"]="bad"
            elif kind=="gross":l["rows"][0]["gross_mark_rub"]="99"
            elif kind=="equity":p["book"]["cash"]="777"
            elif kind=="stale_ledger":l["paper_observed_at"]="2026-12-24T15:00:00+00:00"
            elif kind=="duplicate":l["rows"].append(l["rows"][0])
            with self.subTest(kind=kind), self.assertRaises((ValueError,KeyError)):
                audit(p,l,r)

    def test_valid_panel_and_signed_covariance(self):
        a=audit(*sample(),panel())
        c=a["correlation"]
        self.assertEqual(c["status"],"conditional_sample_only")
        self.assertEqual(c["correlation_matrix"],[[1.0,1.0],[1.0,1.0]])
        self.assertGreater(c["volatility"]["current"]["sample_daily_pct"],0)
        self.assertEqual(c["volatility"]["current"],c["volatility"]["equal_issuer"])

    def test_panel_guard(self):
        for kind in ("missing","changed","future","short","constant","wrong_source","live"):
            x=panel()
            if kind=="missing":del x["series"]["S"]
            if kind=="changed":x["series"]["L"]["prices"][0]="100"
            if kind=="future":x["sessions"][-1]="2026-12-25"
            if kind=="short":x["sessions"]=x["sessions"][:60]
            if kind=="constant":
                v=x["series"]["S"]
                v["prices"]=["100"]*len(x["sessions"])
                v["panel_sha256"]=hashlib.sha256(json.dumps({"sessions":x["sessions"],"prices":v["prices"]},separators=(",",":")).encode()).hexdigest()
            if kind=="wrong_source":x["series"]["S"]["source_sha256"]="oops"
            if kind=="live":x["trading_enabled"]=True
            with self.subTest(kind=kind):
                c=audit(*sample(),x)["correlation"]
                self.assertEqual(c["status"],"blocked_invalid_price_panel")
                self.assertIsNone(c["correlation_matrix"])

    def test_cli_writes_new_report_only(self):
        p,l,r=sample()
        with TemporaryDirectory() as d:
            root=Path(d)
            data={"experimental-paper.json":p,"held-evidence-ledger-reviewed.json":l,"portfolio-risk-cost.json":r}
            for f,v in data.items():(root/f).write_text(json.dumps(v))
            before={f:(root/f).read_bytes() for f in data}
            a=run(root)
            self.assertEqual(json.loads((root/"portfolio-structure.json").read_text()),a)
            with self.assertRaises(ValueError):run(root,output=root/"experimental-paper.json")
            self.assertEqual({f:(root/f).read_bytes() for f in data},before)
