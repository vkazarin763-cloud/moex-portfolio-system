import copy
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import unittest

from portfolio_engine.paper.corporate_accounting_audit import audit

NOW=datetime(2026,12,25,12,tzinfo=timezone.utc)
def stamp(dt=NOW): return dt.isoformat()
def fill(t,q,p,when,fee,action=None,borrow=None):
    f=dict(id=t+str(when),ticker=t,qty=q,price=p,fee=fee,at=stamp(when),quote=stamp(when-timedelta(seconds=1)),execution_allowed=False)
    if action:f["action"]=action
    if borrow is not None:f["borrow_cost"]=borrow
    return f

def snapshot(day=0):
    now=NOW+timedelta(days=day)
    book=dict(initial="1000",cash="1019.66",equity="1009.66",positions={
        "A":dict(qty=2,avg="10",mark="12",issuer="INN:A"),
        "B":dict(qty=-2,avg="20",mark="17",issuer="INN:B",borrow_accrued=".22")},
        fills=[fill("A",2,"10",NOW-timedelta(days=2),"0"),fill("B",-2,"20",NOW-timedelta(days=1),".12","open")],
        broker=".12",exchange="0",borrow=".22",gross_realized="0",turnover="60",dividends={},
        last=stamp(now),short_apr_assumption=".13")
    paper=dict(book=book,observed_at=stamp(now),research_only=True,trading_enabled=False)
    journal=dict(open_positions=[dict(ticker="A",direction="LONG"),dict(ticker="B",direction="SHORT",borrow_cost=".22")],
                 closed_trades=[],research_only=True,trading_enabled=False)
    risk=dict(research_only=True,trading_enabled=False,source_observed_at=stamp(now),
              calendar=dict(at=stamp(now),source="https://api.finam.ru/docs/rest/",rows={
                  "A":dict(checked_at=stamp(now),complete=True,dividends=[dict(date="2026-12-27",amount="1.50",currency="RUB")],splits=[]),
                  "B":dict(checked_at=stamp(now),complete=True,dividends=[],splits=[])}),
              costs=dict(additional_broker="0",additional_exchange=".04",estimated_exit_broker=".07",
                         estimated_exit_exchange=".02",cost_adjusted_equity="1009.62",liquidation_equity_estimate="1009.53"))
    return paper,journal,risk

def packet(kind="dividend",ticker="A",**extra):
    e=dict(kind=kind,ticker=ticker,issuer_key="INN:"+ticker,id="event1",source_url="https://issuer.example/decision",
           source_sha256="a"*64,published_date="2026-12-24")
    if kind=="dividend":e.update(record_date="2026-12-27",per_share="1.5",currency="RUB",approved=True)
    e.update(extra)
    return dict(schema_version=1,research_only=True,trading_enabled=False,events=[e])

class CorporateAccountingTests(unittest.TestCase):
    def test_fill_cash_borrow_and_future_only(self):
        r=audit(*snapshot())
        a=r["accounting"]; c=r["calendar"]; e=r["tracked_events"]["A|dividend|2026-12-27"]
        self.assertTrue(a["arithmetic_reconciled"])
        self.assertTrue(a["borrow_reconciled"])
        self.assertFalse(a["actual_broker_borrow_verified"])
        self.assertEqual(D(a["booked_dividends_net_signed_rub"]),0)
        self.assertEqual(D(e["conditional_current_gross_rub"]),3)
        self.assertEqual(e["status"],"scheduled_date_only")
        self.assertFalse(c["historical_event_coverage_verified"])
        self.assertEqual(c["current_tickers_without_source_backed_issuance_event"],["A","B"])

    def test_approved_decision_not_cash_or_entitlement(self):
        r=audit(*snapshot(),reviewed=packet())
        e=r["reviewed_events"][0]
        self.assertIsNone(e["entitlement_qty"]); self.assertIsNone(e["booked_cash_rub"])
        self.assertEqual(e["status"],"approved_no_verified_settlement_cutoff_or_payment")

    def test_disappearing_future_and_elapsed_dates_preserved(self):
        old=audit(*snapshot())
        p,j,r=snapshot(1); r["calendar"]["rows"]["A"]["dividends"]=[]
        nxt=audit(p,j,r,previous=old)
        event=nxt["tracked_events"]["A|dividend|2026-12-27"]
        self.assertEqual(event["status"],"disappeared_from_calendar_verify_not_cancelled")
        self.assertIsNone(event["conditional_current_gross_rub"])
        p,j,r=snapshot(3); r["calendar"]["rows"]["A"]["dividends"]=[]
        later=audit(p,j,r,previous=nxt)
        self.assertEqual(later["tracked_events"]["A|dividend|2026-12-27"]["status"],"date_passed_verify_not_paid_or_effective")

    def test_duplicates_and_revised_values_flagged_no_conditional_cash(self):
        p,j,r=snapshot()
        r["calendar"]["rows"]["A"]["dividends"].append(dict(date="2026-12-27",amount="2",currency="RUB"))
        x=audit(p,j,r)
        e=x["tracked_events"]["A|dividend|2026-12-27"]
        self.assertEqual(e["status"],"conflicting_calendar_evidence")
        self.assertIsNone(e["conditional_current_gross_rub"])
        self.assertEqual(x["calendar"]["covered_current_positions"],1)

    def test_verified_settlement_and_payment_packet_missing_book_cash(self):
        p,j,r=snapshot(3)
        event=packet(trade_cutoff_at=stamp(NOW+timedelta(days=1)),settlement_cutoff_verified=True,
                     paid_at=stamp(NOW+timedelta(days=3)),payment_confirmed=True)
        x=audit(p,j,r,reviewed=event)
        self.assertEqual(D(x["reviewed_events"][0]["entitlement_qty"]),2)
        self.assertEqual(D(x["reviewed_events"][0]["expected_gross_rub"]),3)
        self.assertTrue(any(y["kind"]=="paid_event_missing_from_paper_book" for y in x["issues"]))
        self.assertEqual(D(x["accounting"]["booked_dividends_net_signed_rub"]),0)

    def test_short_signed_entitlement_not_assumed_actual_charge(self):
        p,j,r=snapshot(3)
        event=packet(ticker="B",trade_cutoff_at=stamp(NOW+timedelta(days=1)),settlement_cutoff_verified=True)
        e=audit(p,j,r,reviewed=event)["reviewed_events"][0]
        self.assertEqual(D(e["expected_gross_rub"]),-3)
        self.assertIsNone(e["booked_cash_rub"])

    def test_unknown_payment_booking_flagged(self):
        p,j,r=snapshot(); p["book"]["dividends"]={"unknown":"3"}
        x=audit(p,j,r)
        self.assertTrue(any(y["kind"]=="booked_dividend_without_verified_cutoff_payment_packet" for y in x["issues"]))
        self.assertFalse(x["accounting"]["arithmetic_reconciled"])

    def test_exact_split_replay_detects_unadjusted_qty_and_basis(self):
        e=packet("split",old_ratio="1",new_ratio="2",effective_at=stamp(NOW-timedelta(hours=1)),effective_instant_verified=True,split_execution_confirmed=True)
        x=audit(*snapshot(),reviewed=e)
        self.assertEqual(x["applied_split_replay"][0]["after"],"4")
        self.assertIn("A",x["split_basis_review_required_tickers"])
        self.assertEqual({y["check"] for y in x["accounting"]["differences"]},{"qty:A","avg:A"})
        self.assertFalse(x["unadjusted_return_comparison_allowed"])

    def test_scheduled_split_does_not_become_executed_automatically(self):
        e=packet("split",old_ratio="1",new_ratio="2",effective_at=stamp(NOW-timedelta(hours=1)),effective_instant_verified=True)
        x=audit(*snapshot(),reviewed=e)
        self.assertEqual(x["applied_split_replay"],[])
        self.assertIn("A",x["split_basis_review_required_tickers"])
        self.assertEqual(x["reviewed_events"][0]["status"],"scheduled_split_date_passed_execution_unverified")

    def test_fractional_split_and_calendar_missing_exact_instant(self):
        e=packet("split",old_ratio="3",new_ratio="1",effective_at=stamp(NOW-timedelta(hours=1)),effective_instant_verified=True,split_execution_confirmed=True)
        x=audit(*snapshot(),reviewed=e)
        self.assertIn("A",x["split_basis_review_required_tickers"])
        self.assertTrue(any(y["kind"]=="split_fractional_or_ambiguous_basis" for y in x["issues"]))
        p,j,r=snapshot();r["calendar"]["rows"]["A"]["splits"]=[dict(date="2026-12-26",old_ratio="1",new_ratio="10")]
        x=audit(p,j,r)
        self.assertIn("A",x["split_basis_review_required_tickers"])

    def test_issuance_same_class_relative_dilution_no_position_mutation(self):
        e=packet("issuance",shares_before="100",shares_after="125",same_share_class_verified=True,effective_at=stamp(NOW))
        p,j,r=snapshot(); original=copy.deepcopy(p)
        x=audit(p,j,r,reviewed=e)
        self.assertEqual(D(x["reviewed_events"][0]["relative_ownership_dilution_pct_if_no_subscription"]),20)
        self.assertEqual(p,original)
        self.assertEqual(x["calendar"]["current_tickers_without_source_backed_issuance_event"],["B"])
        self.assertFalse(x["calendar"]["issuance_coverage_verified"])

    def test_bad_issuer_unknown_cutoff_future_publication(self):
        for e in [packet(issuer_key="INN:OTHER"),packet(trade_cutoff_at=stamp(NOW)),packet(published_date="2026-12-26")]:
            x=audit(*snapshot(),reviewed=e)
            self.assertFalse(x["reviewed_events"])
            self.assertTrue(any(y["kind"]=="invalid_reviewed_event" for y in x["issues"]))

    def test_duplicate_fill_mixed_snapshot_and_orders_fail_closed(self):
        p,j,r=snapshot(); p["book"]["fills"].append(p["book"]["fills"][1])
        with self.assertRaisesRegex(ValueError,"duplicate_fill"):audit(p,j,r)
        p,j,r=snapshot(); r["source_observed_at"]=stamp(NOW-timedelta(hours=1))
        with self.assertRaisesRegex(ValueError,"mixed_snapshot"):audit(p,j,r)
        p,j,r=snapshot();p["book"]["fills"][0]["execution_allowed"]=True
        with self.assertRaisesRegex(ValueError,"invalid_fill"):audit(p,j,r)

    def test_missing_borrow_record_never_assumed_zero(self):
        p,j,r=snapshot(); del p["book"]["positions"]["B"]["borrow_accrued"]
        x=audit(p,j,r); self.assertFalse(x["accounting"]["borrow_reconciled"])
        self.assertTrue(any(y["kind"]=="borrow_history_incomplete" for y in x["issues"]))

if __name__=="__main__":unittest.main()
