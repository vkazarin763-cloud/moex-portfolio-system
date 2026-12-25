import copy
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import unittest

from portfolio_engine.paper.performance_audit import compare

BASE = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
def snap(day=0, mark="110", index_return=("0","0")):
    now = BASE+timedelta(days=day)
    stamp = now.isoformat()
    book = dict(initial="1000", cash="799", equity=str(D("799")+2*D(mark)),
                last=stamp, fills=[{"id":"paper-first"}],
                gross_realized="0", broker="0", exchange="1", borrow="0",
                dividends={}, unrealized=str(2*(D(mark)-D("100"))), net_realized="-1",
                stale_marks=[], valuation_complete=True,
                positions={"A":dict(qty=2, avg="100", mark=mark, mark_at=stamp, mark_fresh=True)})
    model_eq = D(book["equity"])
    jr = dict(open_positions=[dict(ticker="A", qty=2, direction="LONG", mark=mark,
                                    entry_price="100", unrealized_pnl=book["unrealized"],
                                    net_pnl=str(D(book["unrealized"])-1))],
              closed_trades=[], closed_net_pnl="0")
    quality = dict(model_equity=book["equity"], source_observed_at=stamp, benchmarks={})
    for t,ret in zip(("IMOEX","RGBITR"), index_return):
        quality["benchmarks"][t] = dict(
            status="indicative", at=stamp, index_at=stamp, offset_seconds=0,
            complete_marks=True, synchronous=True, index_return_pct=ret,
            baseline=dict(ledger="paper-first", at=BASE.isoformat(), index_at=BASE.isoformat(),
                          price="100", equity="1019", valuation_complete=True, offset_seconds=0))
    risk = dict(source_observed_at=stamp, costs=dict(
        tariff="test", buy_broker_pct="0",sell_broker_pct=".28",
        securities_margin_public_apr_pct="13",exchange_taker_pct_each_side=".03",
        booked_broker="0", booked_exchange="1", booked_borrow="0",
        additional_exchange="2", additional_broker="0", estimated_exit_broker="3",
        estimated_exit_exchange="1", cost_adjusted_equity=str(model_eq-2),
        cost_adjusted_pnl=str(model_eq-1002), liquidation_equity_estimate=str(model_eq-6),
        liquidation_pnl_estimate=str(model_eq-1006), limitations=[]))
    paper=dict(book=book, observed_at=stamp)
    for o in (paper,jr,quality,risk):
        o.update(research_only=True,trading_enabled=False)
    return paper,jr,quality,risk

class PerformanceAuditTests(unittest.TestCase):
    def test_book_costs_open_and_closed_are_separate(self):
        r=compare(*snap())
        m=r["model"]
        self.assertEqual(D(m["closed_net_journal_rub"]),0)
        self.assertEqual(D(m["open_gross_marked_pnl_rub"]),20)
        self.assertEqual(D(m["open_net_journal_rub"]),19)
        self.assertEqual(D(m["book_net_realized_includes_open_costs_rub"]),-1)
        self.assertEqual(D(m["cost_adjusted_pnl_rub"]),17)
        self.assertEqual(D(m["liquidation_pnl_estimate_rub"]),13)
        self.assertEqual(r["comparison_status"],"baseline_established_no_return_yet")
        self.assertIsNone(r["benchmarks"]["IMOEX"]["excess_pct_points"])

    def test_common_paired_return_uses_adjusted_nav_and_index_factor(self):
        old=compare(*snap())
        r=compare(*snap(1,"120",("1","0.5")),previous=old)
        self.assertEqual(r["comparison_status"],"comparable_price_and_ofz_index_observation")
        expected=(D(1037)/D(1017)-1)*100
        self.assertEqual(D(r["benchmarks"]["IMOEX"]["portfolio_return_pct"]),expected)
        self.assertEqual(D(r["benchmarks"]["IMOEX"]["excess_pct_points"]),expected-1)
        self.assertEqual(D(r["benchmarks"]["RGBITR"]["index_return_pct"]),D(".5"))
        self.assertEqual(r["elapsed_seconds"],86400)

    def test_baseline_after_prior_incomplete_index_data_not_since_inception(self):
        p,j,q,c=snap()
        q["benchmarks"]["IMOEX"]["complete_marks"]=False
        p["book"]["stale_marks"]=["A"]
        p["book"]["valuation_complete"]=False
        old=compare(p,j,q,c)
        self.assertIsNone(old["anchor"])
        after=compare(*snap(1,"120",("2","1")),previous=old)
        self.assertEqual(after["comparison_status"],"baseline_established_no_return_yet")
        r=compare(*snap(2,"130",("3","2")),previous=after)
        self.assertEqual(D(r["benchmarks"]["IMOEX"]["index_return_pct"]),(D("1.03")/D("1.02")-1)*100)
        self.assertEqual(r["anchor"]["at"],(BASE+timedelta(days=1)).isoformat())

    def test_old_quality_reference_incomplete_does_not_poison_new_anchor(self):
        p,j,q,c=snap(1,"120",("2","1"))
        for row in q["benchmarks"].values():
            row["baseline"]["valuation_complete"]=False
            row["baseline"]["index_at"]=(BASE-timedelta(minutes=10)).isoformat()
            row["baseline"]["offset_seconds"]=600
            row["complete_marks"]=False
            row["synchronous"]=False
        newer=compare(p,j,q,c)
        self.assertEqual(newer["comparison_status"],"baseline_established_no_return_yet")
        p,j,q,c=snap(2,"130",("3","2"))
        for row in q["benchmarks"].values():
            row["baseline"]["valuation_complete"]=False
            row["baseline"]["index_at"]=(BASE-timedelta(minutes=10)).isoformat()
            row["baseline"]["offset_seconds"]=600
            row["complete_marks"]=False
            row["synchronous"]=False
        r=compare(p,j,q,c,previous=newer)
        self.assertEqual(r["comparison_status"],"comparable_price_and_ofz_index_observation")
        self.assertEqual(D(r["benchmarks"]["IMOEX"]["index_return_pct"]),(D("1.03")/D("1.02")-1)*100)

    def test_unavailable_index_cannot_fabricate_or_reset_anchor(self):
        old=compare(*snap())
        p,j,q,c=snap(1)
        q["benchmarks"].pop("RGBITR")
        r=compare(p,j,q,c,previous=old)
        self.assertEqual(r["anchor"],old["anchor"])
        self.assertIsNone(r["benchmarks"]["IMOEX"]["portfolio_return_pct"])
        self.assertIn("RGBITR:index_unavailable",r["comparison_blockers"])

    def test_stale_marks_cannot_create_anchor(self):
        p,j,q,c=snap()
        p["book"]["stale_marks"]=["A"]
        p["book"]["valuation_complete"]=False
        r=compare(p,j,q,c)
        self.assertIsNone(r["anchor"])
        self.assertIn("portfolio_marks_incomplete_or_unsynchronised",r["comparison_blockers"])

    def test_future_mark_and_inconsistent_offsets_block(self):
        p,j,q,c=snap()
        p["book"]["positions"]["A"]["mark_at"]=(BASE+timedelta(minutes=1)).isoformat()
        q["benchmarks"]["IMOEX"]["offset_seconds"]=99
        r=compare(p,j,q,c)
        self.assertIn("IMOEX:offset_mismatch",r["comparison_blockers"])
        self.assertIn("portfolio_marks_incomplete_or_unsynchronised",r["comparison_blockers"])

    def test_common_anchor_resets_when_quality_reference_changes(self):
        old=compare(*snap())
        p,j,q,c=snap(1)
        q["benchmarks"]["RGBITR"]["baseline"]["price"]="101"
        r=compare(p,j,q,c,previous=old)
        self.assertEqual(r["history_note"],"quality_index_reference_changed_common_anchor_reset")
        self.assertEqual(r["comparison_status"],"baseline_established_no_return_yet")

    def test_fee_method_change_resets_anchor(self):
        old=compare(*snap())
        p,j,q,c=snap(1)
        c["costs"]["sell_broker_pct"]=".29"
        r=compare(p,j,q,c,previous=old)
        self.assertEqual(r["history_note"],"tariff_method_changed_common_anchor_reset")
        self.assertEqual(r["comparison_status"],"baseline_established_no_return_yet")

    def test_mixed_artifacts_or_invalid_costs_rejected(self):
        p,j,q,c=snap()
        c["source_observed_at"]=(BASE-timedelta(days=1)).isoformat()
        with self.assertRaisesRegex(ValueError,"mixed_snapshot"):
            compare(p,j,q,c)
        p,j,q,c=snap()
        c["costs"]["additional_exchange"]="NaN"
        with self.assertRaisesRegex(ValueError,"nonfinite"):
            compare(p,j,q,c)
        p,j,q,c=snap()
        c["costs"]["cost_adjusted_equity"]="100000"
        with self.assertRaisesRegex(ValueError,"cost_reconciliation"):
            compare(p,j,q,c)

    def test_same_timestamp_is_not_performance(self):
        old=compare(*snap())
        r=compare(*snap(),previous=old)
        self.assertEqual(r["comparison_status"],"baseline_established_no_return_yet")
        self.assertIsNone(r["benchmarks"]["IMOEX"]["excess_pct_points"])

    def test_old_snapshot_rejected(self):
        old=compare(*snap(1))
        with self.assertRaisesRegex(ValueError,"out_of_order"):
            compare(*snap(),previous=old)

    def test_nonpaper_and_position_mismatch_rejected(self):
        p,j,q,c=snap()
        q["trading_enabled"]=True
        with self.assertRaisesRegex(ValueError,"paper_only"):
            compare(p,j,q,c)
        p,j,q,c=snap()
        j["open_positions"][0]["qty"]=3
        with self.assertRaisesRegex(ValueError,"journal_position_value"):
            compare(p,j,q,c)

    def test_unexplained_journal_difference_is_reported_not_called_profit(self):
        p,j,q,c=snap()
        j["open_positions"][0]["net_pnl"]="20"
        r=compare(p,j,q,c)
        self.assertEqual(D(r["model"]["journal_residual_rub"]),-1)
        self.assertIn("unexplained_journal_difference",r["comparison_blockers"])

if __name__=="__main__":
    unittest.main()
