import unittest
from datetime import datetime, timezone
from portfolio_engine.fundamentals.filing_pages import ledger
from portfolio_engine.fundamentals.filing_pairs import coverage, record_revision


def env(row):
    return dict(research_only=True,trading_enabled=False,rows=[row])


class Pages(unittest.TestCase):
    def check(self, row, change=None, year=2027):
        t=row["ticker"]
        facts=[dict(data=dict(metric="operating_cash_flow",page=7,current="1",prior="2",
                  period_end=row["period_end"],source_url=row["source_url"],
                  pdf_sha256=row["pdf_sha256"],unit="million RUB")) for _ in range(2)]
        facts[1]["data"]["metric"]="profit_for_period"
        if change:
            facts[1]["data"].update(change)
        packet=dict(ticker=t,facts=facts)
        pair=dict(issuer_key="A",packet=packet,packet_sha256=record_revision(packet),
                  source=dict(url=row["source_url"],period_end=row["period_end"],diagnostic_only=True))
        q=env(dict(issuer_key="A",ticker=t,execution_allowed=False))
        data=env(dict(issuer_key="A",tickers=[t],preliminary_metrics=dict(ticker=t,reasons=["ticker_match_only"])))
        r=coverage(q,{"A":pair},data,page_cutoff=datetime(year,1,1,tzinfo=timezone.utc))["rows"][0]
        self.assertFalse(r["gate_pass"] or r["execution_allowed"])
        self.assertIn("consolidation_scope_pending",r["filing"]["flags"])
        return r["historical_review"]

    def test_all(self):
        rows=ledger()["rows"]
        self.assertEqual(len(rows),8)
        for row in rows:
            h=self.check(row)
            self.assertFalse(h["current"] or h["independent_review"])
            self.assertEqual(row["scope"],"consolidated interim unaudited")
            self.assertEqual(row["comparison_end"],row["period_end"].replace("2026","2025"))
            if row["ticker"]=="ZAYM":
                self.assertEqual(row["metrics"][0]["name"],"net_interest_margin")
                self.assertEqual(row["metrics"][0]["change_pct"],"-16.14")
                self.assertEqual(row["unit"],"RUB_thousand")
                self.assertIn("lender",h["route"])

    def test_mismatch(self):
        r=ledger()["rows"][0]
        for c in [dict(pdf_sha256="0"*64),dict(scope="standalone"),dict(comparison_end=None),dict(unit="million USD"),dict(period_end="2025-06-30"),
                  dict(metric="revenue",current="-759014"),dict(source_url="unknown")]:
            self.assertIsNone(self.check(r,c))
        self.assertIsNone(self.check(dict(r,ticker="FIXR")))
        self.assertIsNone(self.check(r,year=2026))
