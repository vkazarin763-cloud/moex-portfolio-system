import unittest
from copy import deepcopy
from interim import comparison,attach_interim,MSNG,OBSERVED,PARTIAL,ANCHORS
from adapter import pair,stamp

class Interim(unittest.TestCase):
    def test_dates(self):
        for cut in ["2026-10-30T00:00:00Z","2026-11-03T00:00:00Z","2027-01-01T04:40:00Z"]:
            self.assertIsNone(comparison(MSNG,cut))

    def test_restated(self):
        out=comparison(MSNG,OBSERVED)
        self.assertEqual(out["hits"],3)
        self.assertIsNone(out["financial"])
        for v,expected in zip(out["metrics"].values(),[-2.251378,-2.605669,-17.120352]):
            self.assertAlmostEqual(float(v["delta"]),expected,places=5)

    def test_revision_remains_blocked(self):
        with self.assertRaises(ValueError):
            pair(dict(MSNG,known=OBSERVED,revision_status="prior_restated",scope="IFRS_group"),"industrial",stamp(OBSERVED))

    def test_mutations(self):
        for k,v in (("operating_profit",[3253,-16]),("other_interest_expense",[789,697]),
                    ("other_interest_expense",[373,224]),("unit","RUB"),("sha256","a"*64)):
            with self.assertRaises(ValueError):
                comparison(dict(MSNG,**{k:v}),OBSERVED)

    def test_partial(self):
        self.assertIsNone(PARTIAL["SELG"]["cfo"][1])
        self.assertNotEqual(PARTIAL["PRMD"]["end"],PARTIAL["PRMD"]["operational_only"]["end"])
        rows=[dict(ticker=t,issuer_key=a,isin=b,gics=55,review={"status":"UNKNOWN"}) for t,(a,b) in ANCHORS.items()]
        old=deepcopy(rows)
        attach_interim(rows,OBSERVED)
        for r,before in zip(rows,old):
            note=r.pop("interim_trace")
            self.assertFalse(note["execution_allowed"] or note["paper_fill_allowed"])
            self.assertEqual(r,before)
        rows[0]["isin"]="wrong"
        with self.assertRaises(ValueError): attach_interim(rows,OBSERVED)
