import unittest,json
from pathlib import Path
from filing_sample import attach,publication_ready

class Trace(unittest.TestCase):
    cut="2027-01-01T04:40:00+00:00"
    def setUp(self):
        pins=json.loads(Path(__file__).with_name("filings.json").read_bytes())
        self.rows=[dict(ticker=k,cohort="loss",reproduced_same_duration=[[2025,12]],
                   documents=[dict(**d,months=12,year=int(d["end"][:4]),normalized={"cfo":{"amount":"0"}},
                               replay="reproduced",source_sha256="1"*64,retrieved="2026-12-01T00:00:00Z")
                              for d in v["documents"]]) for k,v in pins.items()]

    def test_unknown_and_zero(self):
        attach(self.rows,self.cut)
        for r in self.rows:
            obj=r["historical_filing_trace"]
            self.assertFalse(obj["pit"] or obj["eligible"])
            d=obj["documents"][0]
            self.assertFalse(publication_ready(d,self.cut))
            self.assertEqual(d["archive_lines"]["cfo"]["amount"],"0")

    def test_future_publication(self):
        self.assertFalse(publication_ready(dict(publication="2027-02-01T00:00:00Z",retrieved=self.cut),self.cut))

    def test_binding(self):
        for k,v in (("url","https://example.invalid"),("pdf_sha256","0"*64),("retrieved","2028-01-01T00:00:00Z")):
            d=self.rows[0]["documents"][0]
            old=d[k]
            d[k]=v
            with self.assertRaises(ValueError): attach(self.rows,self.cut)
            d[k]=old
