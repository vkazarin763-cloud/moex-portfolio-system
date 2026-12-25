import unittest
from decimal import Decimal as D
from portfolio_engine.paper.risk_cost_report import audit, exchange_est, parse_calendar

def fixture():
    paper=dict(research_only=True,trading_enabled=False,observed_at="2026-12-24T15:00:00+00:00",
        book=dict(equity="100000",initial="100000",cash="85000",borrow="10",broker="28",exchange="0",
                  available_cash="75000",short_reserved_cash="10000",drawdown="-.01",max_drawdown="-.02",
                  stale_marks=["B"],valuation_complete=False,
                  fills=[dict(qty=200,price="100"),dict(qty=-50,price="100")],
                  positions={"A":dict(qty=200,mark="100",issuer="a",sector="industry"),
                             "B":dict(qty=-50,mark="100",issuer="b",sector="industry")}),
        decisions=[dict(status="open_deferred",blockers=["research_gate"])])
    journal=dict(research_only=True,trading_enabled=False,
        open_positions=[dict(ticker="A",direction="LONG",mark_fresh=True,net_pnl="10"),
                        dict(ticker="B",direction="SHORT",mark_fresh=False,net_pnl="15")],
        closed_trades=[])
    return paper,journal

class AuditTests(unittest.TestCase):
    def test_fee_and_liquidation(self):
        p,j=fixture()
        r=audit(p,j)
        c=r["costs"]
        self.assertEqual(D(c["additional_exchange"]),D("7.51"))
        self.assertEqual(D(c["cost_adjusted_pnl"]),D("-7.51"))
        self.assertEqual(D(c["estimated_exit_broker"]),D("56"))
        self.assertEqual(D(c["liquidation_pnl_estimate"]),D("-71.02"))
        self.assertEqual(p["book"]["equity"],"100000")

    def test_risk_and_no_closed_win_rate(self):
        p,j=fixture();r=audit(p,j)
        self.assertEqual(D(r["risk"]["gross_pct"]),D(25))
        self.assertEqual(D(r["risk"]["net_pct"]),D(15))
        self.assertEqual(r["risk"]["issuer_above_10pct"],["a"])
        self.assertEqual(r["risk"]["stale_count"],1)
        self.assertIsNone(r["decision_audit"]["by_direction"]["LONG"]["closed_win_pct"])
        self.assertEqual(r["decision_audit"]["by_direction"]["SHORT"]["fresh_open"],0)

    def test_minimum_exchange(self):
        self.assertEqual(exchange_est(D(".01")),D(".02"))

    def test_old_provisional_positive_drawdown_is_not_reported_as_gain(self):
        p,j=fixture()
        p["book"]["drawdown"]=".0028"
        r=audit(p,j)
        self.assertEqual(D(r["risk"]["current_drawdown_pct"]),D(0))
        self.assertTrue(r["risk"]["drawdown_provisional"])

    def test_no_double_count(self):
        p,j=fixture();p["book"]["exchange"]="10"
        self.assertEqual(D(audit(p,j)["costs"]["additional_exchange"]),0)

    def test_calendar_complete_and_truncated(self):
        row={"date":{"year":2027,"month":1,"day":12},"amount":{"value":"10"},"currency":"RUB"}
        result=parse_calendar({"pagination":{"total":1,"has_next":False},"dividends":[row]},"dividends","A@MISX")
        self.assertEqual(result[0]["date"],"2027-01-12")
        self.assertEqual(result[0]["amount"],"10")
        for bad in ({"pagination":{"total":2,"has_next":True},"dividends":[row]}, {"dividends":[]},
                    {"pagination":{"total":2,"has_next":False},"dividends":[row]}):
            with self.assertRaises(ValueError): parse_calendar(bad,"dividends","A@MISX")

if __name__=="__main__":
    unittest.main()
