import unittest,json
from hashlib import sha256
from adapter import classify,decode,stress,pair,stamp
import test_short

class Integration(unittest.TestCase):
    def setUp(self):
        f=test_short.Checks()
        f.setUp()
        self.now=f.at
        src=dict(url="https://example.invalid/test",sha256="a"*64,published=self.now,known=self.now)
        self.r=dict(issuer_key="TEST",ticker="TEST",isin="RU0000000001",gics=10,sector="energy")
        i=dict(self.r,**src,member=True,board="TQBR",route="industrial",share_class="ordinary",
               valid_from=self.now,valid_until="2027-01-02T16:00:00Z",sector_tr="TEST_TR")
        p=f.x["panel"]
        p.update(membership=dict(src,whole_window=True,binding=[i["isin"],i["sector_tr"]]),
                 actions=dict(src,isin=i["isin"]),sessions=dict(src,board="TQBR",closes=p["calendar"],latest_closed=self.now),
                 sources={k:dict(src,series=v,basis=p["basis"]) for k,v in
                          (("stock",i["isin"]),("index","MCFTR"),("sector",i["sector_tr"]))})
        def period(y,n):
            return dict(start=str(y)+"-01-01",end=str(y)+"-09-30",
                metrics={k:dict(unit=u,page=1,level=n) for k,u in
                         (("operating_margin_pp","percent"),("cfo_margin_pp","percent"),("coverage_change_x","times"))})
        doc=dict(src,scope="IFRS_group",revision_status="original_reviewed",scale="million",
                 currency="RUB",route="industrial",same_perimeter=True,period_end="2026-09-30T00:00:00Z",
                 periods=[period(2025,3),period(2026,0)],binding=["TEST",i["isin"],"ordinary"])
        self.e=dict(identity=i,filing=doc,panel=p)

    def result(self):
        return classify(self.r,self.e,self.now)

    def test_digest(self):
        raw=json.dumps(dict(schema="short-pit/1",rows=[self.e],cutoff=self.now)).encode()
        pin=sha256(raw).hexdigest()
        self.assertEqual(decode(raw,pin,self.now)["TEST"],self.e)
        with self.assertRaises(ValueError): decode(raw+b" ",pin,self.now)

    def test_zero_and_no_fill(self):
        r=self.result()
        self.assertEqual(r["status"],"SHORT_RESEARCH")
        self.assertFalse(r["execution_allowed"] or r["paper_fill_allowed"])
        self.e["filing"]["periods"][1]["metrics"]["coverage_change_x"]["level"]=None
        self.assertIsNone(self.result()["financial"])

    def test_watch(self):
        self.e["panel"]["sector"][-1]["level"]=80
        self.assertEqual(self.result()["status"],"WATCH")

    def test_overlap(self):
        self.e["filing"]["periods"][1]["start"]="2025-09-30"
        self.assertEqual(self.result()["status"],"UNKNOWN")

    def test_restated(self):
        self.e["filing"]["revision_status"]="restated"
        self.assertIsNone(self.result()["financial"])

    def test_mismatch(self):
        for key,v in [("currency","USD"),("scale",None),("binding",[]),("scope","parent")]:
            old=self.e["filing"][key]
            self.e["filing"][key]=v
            self.assertIsNone(self.result()["financial"])
            self.e["filing"][key]=old

    def test_sector_and_price(self):
        p=self.e["panel"]
        p["sources"]["index"]["series"]="IMOEX"
        self.assertIsNone(self.result()["weak"])
        p["sources"]["index"]["series"]="MCFTR"
        p["sector"].pop()
        self.assertIsNone(self.result()["weak"])

    def test_late(self):
        self.e["identity"]["known"]="2027-01-01T00:00:00Z"
        self.assertEqual(self.result()["status"],"UNKNOWN")

    def test_stale(self):
        self.assertEqual(classify(self.r,self.e,"2026-12-30T16:31:00Z")["status"],"UNKNOWN")

    def test_routes(self):
        for route,keys in [("bank",("roe_pp","nim_pp","capital_ratio_pp")),
                           ("holding",("nav_per_share_pct","dividend_cover_change_x","cash_interest_cover_change_x"))]:
            f=self.e["filing"]
            f["route"]=route
            for p,n in zip(f["periods"],(3,2)):
                p["metrics"]={k:dict(level=n,page=2,unit="percent" if route=="bank" else
                                 "RUB_per_share" if k.endswith("_pct") else "times") for k in keys}
            self.assertLess(pair(f,route,stamp(self.now))[keys[0]],0)

    def test_gap_and_dividend(self):
        self.assertGreater(stress(100,80,130,50,26,7,2)["deficit"],0)
        self.assertFalse(stress(100,80,130,50,26,7,2)["paper_fill_allowed"])
