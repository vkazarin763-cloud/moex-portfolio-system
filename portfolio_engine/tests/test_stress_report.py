from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from portfolio_engine.paper.stress_report import audit, run


TS = "2026-12-25T15:00:00+00:00"


def sample():
    p = {
        "research_only": True, "trading_enabled": False, "observed_at": TS,
        "book": {"equity": "1000", "cash": "850", "short_apr_assumption": ".13",
                 "valuation_complete": True, "stale_marks": [],
                 "positions": {"L": {"qty": 10, "mark": "20", "mark_fresh": True},
                               "S": {"qty": -5, "mark": "10", "mark_fresh": True}}}}
    r = {"research_only": True, "trading_enabled": False, "source_observed_at": TS,
         "costs": {"cost_adjusted_equity": "990", "additional_exchange": "10", "additional_broker": "0"},
         "calendar": {"at": TS, "rows": {t: {"complete": True, "checked_at": TS, "splits": [],
                        "dividends": [{"date": "2027-01-03", "amount": "1", "currency": "RUB"}]}
                    for t in ("L", "S")}}}
    return p,r


class StressReportTest(unittest.TestCase):
    def test_signed_market_and_cost_base(self):
        p,r=sample()
        before=deepcopy((p,r))
        a=audit(p,r)
        self.assertEqual((p,r),before)
        self.assertEqual(a["market"][0]["delta_rub"],"-15.00")
        self.assertEqual(a["market"][1]["delta_rub"],"-30.00")
        self.assertEqual(a["market"][3]["delta_rub"],"-50.00")
        self.assertEqual(a["market"][3]["hypothetical_equity_rub"],"940.00")

    def test_rate_and_fx_are_conditional(self):
        a=audit(*sample())
        self.assertEqual(a["rate"]["delta_rub"],"-0.37")
        self.assertIsNone(a["rate"]["valuation_price_effect"])
        self.assertEqual(a["fx"]["conditional_min"]["delta_rub"],"-25.00")
        self.assertEqual(a["fx"]["conditional_max"]["delta_rub"],"25.00")
        self.assertIsNone(a["fx"]["modeled_point_estimate"])

    def test_dividend_long_lost_and_short_avoided(self):
        d=audit(*sample())["dividend_cancellation"]
        self.assertEqual(d["known_long_receipts_lost_rub"],"10.00")
        self.assertEqual(d["known_short_payments_avoided_rub"],"5.00")
        self.assertEqual(d["known_conditional_delta_rub"],"-5.00")
        self.assertFalse(d["entitlement_verified"])

    def test_dividend_currency_split_duplicate_missing_and_stale(self):
        for kind in ("currency","split","duplicate","missing","stale","date"):
            p,r=sample()
            row=r["calendar"]["rows"]["L"]
            if kind=="currency": row["dividends"][0]["currency"]="USD"
            elif kind=="split": row["splits"]=[{"date":"2026-12-30"}]
            elif kind=="duplicate":row["dividends"]*=2
            elif kind=="missing":del row["dividends"]
            elif kind=="stale":row["checked_at"]="2026-12-24T15:00:00+00:00"
            elif kind=="date":row["dividends"][0]["date"]="2026-12-25"
            with self.subTest(kind=kind):
                d=audit(p,r)["dividend_cancellation"]
                self.assertEqual(d["unknown_tickers"],["L"])
                self.assertEqual(d["known_conditional_delta_rub"],"5.00")
                self.assertFalse(d["complete_calendar"])

    def test_missing_calendar_not_zero_exposure(self):
        p,r=sample()
        del r["calendar"]
        d=audit(p,r)["dividend_cancellation"]
        self.assertIsNone(d["known_conditional_delta_rub"])
        self.assertEqual(d["unknown_tickers"],["L","S"])

    def test_guards(self):
        for kind in ("live","timestamp","equity","mark","cost","negative_cost","fractional"):
            p,r=sample()
            if kind=="live":r["trading_enabled"]=True
            elif kind=="timestamp":r["source_observed_at"]="2026-12-26T15:00:00+00:00"
            elif kind=="equity":p["book"]["cash"]="700"
            elif kind=="mark":p["book"]["positions"]["L"]["mark"]="Infinity"
            elif kind=="cost":r["costs"]["cost_adjusted_equity"]="999"
            elif kind=="negative_cost":r["costs"]["additional_exchange"]="-10"
            elif kind=="fractional":p["book"]["positions"]["L"]["qty"]="1.5"
            with self.subTest(kind=kind), self.assertRaises((ValueError,ArithmeticError)):
                audit(p,r)

    def test_stale_report_is_indicative(self):
        p,r=sample()
        p["book"]["positions"]["L"]["mark_fresh"]=False
        a=audit(p,r)
        self.assertEqual(a["status"],"indicative_stale_marks")
        self.assertEqual(a["stale_tickers"],["L"])

    def test_entrypoint_preserves_inputs(self):
        p,r=sample()
        with TemporaryDirectory() as d:
            root=Path(d)
            pfile=root/"experimental-paper.json"
            rfile=root/"portfolio-risk-cost.json"
            pfile.write_text(json.dumps(p))
            rfile.write_text(json.dumps(r))
            before=(pfile.read_bytes(),rfile.read_bytes())
            a=run(root)
            self.assertEqual(json.loads((root/"portfolio-stress.json").read_text()),a)
            self.assertEqual(set(a["input_sha256"]),{pfile.name,rfile.name})
            with self.assertRaises(ValueError):run(root,pfile)
            self.assertEqual((pfile.read_bytes(),rfile.read_bytes()),before)
