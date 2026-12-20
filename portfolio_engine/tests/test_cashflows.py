import json
from pathlib import Path
import unittest

from portfolio_engine.cashflows.ledger import analyze, build
from portfolio_engine.cashflows.reconcile import compare, load_projection


class TestCashflows(unittest.TestCase):
    def setUp(self):
        self.row = dict(filed=1,imputed=0,articulated=1,outlier=0,financial=0,simplified=0,
                        line_4100=3,line_4110=4,line_4120=-1,line_4221=-7)
        self.record = dict(published_correction_date="2026-04-04",
                           checks={"4100":"equal","4221":"opposite_payment_sign"})

    def test_signed_flow(self):
        status, metrics = analyze(self.row,self.record,2025)
        self.assertEqual(status,"matched_research_proxy")
        self.assertEqual(metrics["fcf_proxy"]["value"],"-4")
        self.assertIsNone(metrics["operating_receipts"]["published_at"])
        self.assertEqual(metrics["fcf_proxy"]["published_at"],"2026-04-04")

    def test_no_invented_zero_or_repairs(self):
        for k,v in (("line_4221",None),("line_4100",4),("line_4221",7),("filed",0),
                    ("imputed",1),("articulated",0),("financial",1),("outlier",1)):
            with self.subTest(field=k):
                _, metrics = analyze(dict(self.row,**{k:v}),self.record,2025)
                self.assertNotIn("fcf_proxy",metrics)

    def test_publication_gate(self):
        self.assertNotIn("fcf_proxy",analyze(self.row,{},2025)[1])
        self.record["published_correction_date"]="2025-02-01"
        with self.assertRaises(ValueError):
            analyze(self.row,self.record,2025)

    def test_sign_only_for_payment(self):
        f = dict(forms={"fundsMovement":"0710005"}, financial_fields={"raw_values":{
            "fundsMovement.current4221":7, "fundsMovement.current4100":-3}})
        self.assertEqual(compare(self.row,f,"4100"),"different")
        self.assertEqual(compare(self.row,f,"4221"),"opposite_payment_sign")
        f["forms"]["fundsMovement"]="0710001"
        self.assertEqual(compare(self.row,f,"4221"),"missing_form")

    def test_real_cache(self):
        parts,digest = load_projection()
        checks=json.loads(Path("docs/portfolio/data/gir_checks.json").read_text())
        self.assertEqual(checks["projection_sha256"],digest)
        data = build(parts,checks["records"])
        self.assertEqual(len(data["observations"]),434)
        self.assertFalse(any(row["eligible"] for row in data["observations"]))
        self.assertEqual([x["matched_research_proxy"] for x in data["summary"].values()],[100,95])
        with self.assertRaises(ValueError):
            build(parts,checks["records"]*2)
