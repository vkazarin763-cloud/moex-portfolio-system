import unittest
from portfolio_engine.fundamentals import expectations as e


class Ledger(unittest.TestCase):
    def setUp(self):
        self.rows = e.data()
        self.t = self.rows[0]["target"]
        self.y = self.rows[4]["target"]
        self.src = "https://example.org/test"

    def test_dom(self):
        h=e.report()["historical_domrf"]
        self.assertEqual(h["delta"],"-18")
        self.assertAlmostEqual(float(h["pct"]),-0.0208514,places=6)
        self.assertTrue(h["historical_only"])
        with self.assertRaises(ValueError):
            e.surprise(self.rows,self.t,e.OBSERVED)

    def test_reconstructed_publication(self):
        cutoff = "2026-10-29T10:09:00+03:00"
        self.assertIsNone(e.surprise(self.rows, self.t, cutoff))
        historical = e.surprise(self.rows, self.t, cutoff, historical=True)
        self.assertEqual(historical["delta"], "-18")
        self.assertTrue(historical["historical_only"])

    def test_channel_separation(self):
        items=e.report()["current"]
        f=next(i for i in items if i["target"]==self.rows[2]["target"])
        self.assertEqual(f["model_minus_management"],"490.5")
        self.assertIsNone(f["model_minus_consensus"])
        self.assertEqual(f["channels"]["consensus"]["status"],"missing")
        for k in ("SBER","NVTK"):
            entries=[i for i in items if i["target"]["ticker"]==k]
            self.assertEqual(len(entries),2)
            self.assertTrue(all(i["channels"]["management"]["status"]=="missing" for i in entries))

    def test_withdrawal(self):
        for day,want in [("2026-07-29T09:00:00Z","missing"),("2026-08-01T00:00:00Z","published"),
                         ("2026-11-01T00:00:00Z","withdrawn"),("2026-12-11T00:00:00Z","reinstated")]:
            v=e.view(self.rows,self.y,day,historical=True)["channels"]["management"]
            self.assertEqual(v["status"],want)
            if want=="withdrawn":
                self.assertIsNone(v["value"])
            self.assertEqual(e.view(self.rows,self.y,day)["channels"]["management"]["status"],"missing")
        revenue=self.rows[5]["target"]
        self.assertEqual(e.view(self.rows,revenue,e.OBSERVED)["channels"]["management"]["status"],"withdrawn")

    def test_single(self):
        r=e.event(self.t,"single_analyst","published","1","2026-10-21T00:00:00Z",self.src,count=1)
        self.assertIsNone(e.surprise([r,self.rows[1]],self.t,e.OBSERVED,historical=True))
        for n in (0,1,True):
            with self.assertRaises(ValueError):
                e.event(self.t,"consensus","published","1",e.OBSERVED,self.src,count=n,independent=True)
        with self.assertRaises(ValueError):
            e.event(self.t,"consensus","published","1",e.OBSERVED,e.sb.PIN,count=3,independent=True)

    def test_dimensions(self):
        for key,val in [("currency","USD"),("scope","owner"),("unit","billion"),
                        ("metric","eps"),("start","2026-07-01")]:
            t=dict(self.t,**{key:val})
            actual=e.event(t,"actual","published","2","2026-10-22T10:00:00Z",self.src)
            panel=e.event(self.t,"consensus","published","1","2026-10-21T10:00:00Z",
                          self.src,count=3,independent=True)
            self.assertIsNone(e.surprise([panel,actual],t,e.OBSERVED,historical=True))

    def test_revisions(self):
        def panel(day,act,value):
            stamp=f"2026-10-{day}T12:00:00Z"
            return e.event(self.t,"consensus",act,value,stamp,self.src,observed=stamp,count=3,independent=True)
        a=panel(10,"published","10")
        b=panel(11,"revised","12")
        w=panel(12,"withdrawn",None)
        c=panel(13,"reinstated","11")
        fact=e.event(self.t,"actual","published","14","2026-10-14T12:00:00Z",self.src)
        self.assertEqual(e.history([a,b])[1]["revision_delta"],"2")
        self.assertIsNone(e.surprise([a,b,w,fact],self.t,e.OBSERVED))
        self.assertEqual(e.surprise([a,b,w,c,fact],self.t,e.OBSERVED)["delta"],"3")
        for rows in ([a,a],[b,a],[a,c],[a,w,w],[a,dict(b,value="14")],[a,w,panel(13,"revised","15")]):
            with self.assertRaises(ValueError):
                e.history(rows)

    def test_future(self):
        with self.assertRaises(ValueError):
            e.event(self.t,"management","published","1","2027-01-01T00:00:00Z",self.src)
        with self.assertRaises(ValueError):
            e.event(self.t,"actual","published","1","2026-09-20T00:00:00Z",self.src)
        self.assertIsNone(e.surprise(self.rows,self.t,"2026-10-27T12:00:00Z",historical=True))

    def test_replay(self):
        self.assertEqual(e.report(),e.report())
        self.assertEqual(len(e.report()["events"]),16)
