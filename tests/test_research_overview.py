import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from portfolio_engine.fundamentals import research_overview as o


class Overview(unittest.TestCase):
    def test_frozen(self):
        with patch.object(o.nv,"inspect",side_effect=AssertionError):
            r=o.overview()
            self.assertEqual(r,o.overview())
        card=r["scorecard"]
        self.assertEqual((card["registered"],card["future"],card["nowcasts"],card["scored"]),(10,5,5,0))
        self.assertEqual(len({f["id"] for f in r["forecasts"]}),10)
        self.assertEqual(card["original_pin"],o.sc.MANIFEST_PIN)
        self.assertFalse(r["trading"])
        self.assertEqual(r["expectations"]["active_consensus_count"],0)
        self.assertTrue(all(f["status"]=="pending" for f in r["forecasts"]))

    def test_x5(self):
        x,c=o.extension()
        self.assertEqual(x["base"],"5169377.045")
        self.assertEqual(x["baselines"]["seasonal"],"5029487")
        self.assertEqual(c["growth_pct"],"11.360")
        self.assertEqual(c["difference_vs_approx_guidance_pp"],"-0.640")
        self.assertIsNone(c["guidance_history"]["revision_delta"])
        self.assertIsNone(c["market_consensus"])

    def test_revision(self):
        for key, value in [("base","0"),("q4_prior","0"),("asof","2027-01-01T00:00:00Z")]:
            p=o.strict_json((o.ROOT/"x5-fy26.json").read_bytes())
            with self.assertRaises(ValueError):
                o.compute(dict(p,**{key:value}))
        p["target"]["metric"]="net_retail_sales"
        with self.assertRaises(ValueError):
            o.compute(p)

    def test_no_duplicates(self):
        x,_=o.extension()
        with self.assertRaises(ValueError):
            o.unique([x,x])
        study=o.overview()["event_study"]
        self.assertEqual(study["hypotheses"],1)
        self.assertFalse(study["secondary"]["independent"])
        self.assertEqual(study["registration_status"],"pending")

    def test_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            r=o.overview(folder)
            self.assertEqual(r["input_mode"],"journal_replay")
            self.assertEqual(list(folder.iterdir()),[])
            with self.assertRaises(ValueError):
                o.overview(folder,expected_head="wrong")
            with self.assertRaises(ValueError):
                o.overview(folder/"missing")

    def test_early(self):
        with self.assertRaises(ValueError):
            o.overview(now=o.parse_clock("2026-12-26T09:00:00Z"))

    def test_first_actual(self):
        x,_=o.extension()
        raw=b"synthetic reviewed table"
        a=dict(target=x["target"],pin=x["pin"],first_release=True,same_basis=True,
               revision=0,locator="synthetic",url="https://www.x5.ru/synthetic",
               sha256=o.sha256(raw).hexdigest(),published="2027-03-21T12:00:00Z",
               observed="2027-03-21T13:00:00Z",prior_total_revenue="4642034",value="5100000")
        now=o.parse_clock(a["observed"])
        score=o.score_x5(x,a,raw,now)
        self.assertEqual(score["naive_errors"]["seasonal"],"70513")
        for key,v in [("revision",1),("first_release",False),("prior_total_revenue","1"),
                      ("observed","2028-01-01T00:00:00Z"),("sha256","wrong")]:
            with self.assertRaises(ValueError):
                o.score_x5(x,dict(a,**{key:v}),raw,now)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"documents").mkdir()
            (root/"documents"/a["sha256"]).write_bytes(raw)
            o.atomic_new(root/"x5"/"first.json",a)
            result=o.overview(root,now=now)
            self.assertEqual(result["scorecard"]["scored"],1)
            self.assertEqual(result["scorecard"]["original_head"],o.sc.MANIFEST_PIN)

    def test_refresh_does_not_rewrite(self):
        def unavailable(key):
            return dict(key=key,status="unavailable",url=o.nv.URLS[key],retrieved="2026-12-26T10:00:00Z")
        with patch.object(o.nv,"inspect",side_effect=unavailable):
            refreshed=o.overview(refresh=True)
        offline=o.overview()
        self.assertEqual(refreshed["forecasts"],offline["forecasts"])
        self.assertEqual(refreshed["scorecard"],offline["scorecard"])
        self.assertEqual(refreshed["sources"]["public_ingest"]["status"]["n9"],"unavailable")
