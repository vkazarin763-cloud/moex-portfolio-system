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

    def test_public_json_refresh(self):
        from datetime import datetime, timezone
        from portfolio_engine.cashflows.refresh import extract
        now = datetime(2026,12,1,tzinfo=timezone.utc)
        record = {"organizationInfo":{"inn":"0123456789"},"period":"2025",
                  "publishedCorrectionDate":"2026-03-19","typeCorrections":[{"type":12,
                  "correction":{"periodType":12,"id":2,"fundsMovement":{"okud":"0710005","current4100":17}}}]}
        def fetch(rows):
            return extract(rows,"INN:0123456789",31,"a"*64,{}, {},now)
        row = fetch([record])[0]
        self.assertIsNone(row["metrics"]["operating_cash_flow"]["unit"])
        self.assertFalse(row["eligible"])
        self.assertEqual(row["published_at"],"2026-03-19")
        self.assertEqual(row["status"],"new_period")
        with self.assertRaises(ValueError):
            fetch([record,record])
        record["organizationInfo"]["inn"]="1234567890"
        with self.assertRaises(ValueError):
            fetch([record])

    def test_stop_on_quota(self):
        from unittest.mock import patch
        from portfolio_engine.cashflows.refresh import batch
        with patch("portfolio_engine.cashflows.refresh.get",side_effect=RuntimeError("HTTP 429")) as http:
            old={(str(i),2025):dict(organization_id=i) for i in range(1,6)}
            data=batch(old,{},0,5,None)
            self.assertEqual(http.call_count,1)
            self.assertEqual(data["records"],[])
            self.assertEqual(data["errors"],{"1":"HTTP 429"})

    def test_cache_integrity(self):
        from tempfile import TemporaryDirectory
        from portfolio_engine.cashflows.rfsd import verify
        with TemporaryDirectory() as d:
            p = Path(d)/"file"
            p.write_bytes(b"abc")
            with self.assertRaises(ValueError):
                verify(p,2025,{2025:(3,"0"*64)})

    def test_dataset_licence_change(self):
        from unittest.mock import Mock
        from portfolio_engine.cashflows.rfsd import discover
        client=Mock()
        client.get.return_value.status_code=200
        client.get.return_value.content=b"{}"
        client.get.return_value.json.return_value={"sha":"a"*40,"cardData":{"license":"unknown"}}
        with self.assertRaises(ValueError):
            discover(client)
        self.assertEqual(client.get.call_count,1)

    def test_issuer_definitions_are_separate(self):
        from portfolio_engine.cashflows.issuers import collect
        data = collect(Path("portfolio_engine/fundamentals"))
        metrics = {r["metric"]:r for r in data["observations"]
                   if r["ticker"] == "GMKN" and r["published_at"] == "2026-07-31"}
        self.assertIn("issuer_fcf",metrics)
        self.assertIn("adjusted_issuer_fcf",metrics)
        self.assertNotIn("operating_cash_flow",metrics)
        self.assertFalse(any(r["eligible"] for r in data["observations"]))
