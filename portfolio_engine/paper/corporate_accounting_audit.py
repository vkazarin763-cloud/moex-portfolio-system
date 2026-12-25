"""Read-only paper fill/cash/borrow and corporate-event continuity checks.

Future calendar rows are NOT payment records, trade cutoffs, or evidence that
historical events are absent. An optional reviewed evidence packet can document
issuer decisions, exact effective split instants, and a separately verified
settlement cutoff and paid cash event. No book, orders, or positions are changed.
"""
from collections import defaultdict, Counter
from datetime import datetime, date
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlparse
import argparse
import json
import re

from .performance_audit import dec, timestamp, require_paper, digest

MOSCOW = ZoneInfo("Europe/Moscow")
TOL = D(".0001")
FUTURE_CALENDAR_FRESH_HOURS = 12


def check_diff(name, expected, actual, differences):
    if abs(expected-actual)>TOL:
        differences.append(dict(check=name, expected=str(expected), actual=str(actual),
                                difference=str(actual-expected)))


def normalized_events(packet, observed, issuer_keys, issues):
    """Validate supplied evidence fields, not independent source authenticity."""
    if not packet:
        return []
    require_paper(packet)
    if packet.get("schema_version")!=1:
        raise ValueError("reviewed_event_schema")
    out=[]; seen=set()
    for e in packet["events"]:
        try:
            ticker=e["ticker"]; kind=e["kind"]; ident=e["id"]
            if not isinstance(ticker,str) or not ticker or not ident or kind not in ("dividend","split","issuance"):
                raise ValueError("event_identity")
            if not issuer_keys.get(ticker) or e.get("issuer_key")!=issuer_keys[ticker]:
                raise ValueError("issuer_identity_unverified")
            source=urlparse(e["source_url"])
            if source.scheme!="https" or not source.netloc or not re.fullmatch(r"[a-f0-9]{64}",e["source_sha256"]):
                raise ValueError("source_reference")
            if date.fromisoformat(e["published_date"])>observed.astimezone(MOSCOW).date():
                raise ValueError("lookahead_source")
            if ident in seen:
                raise ValueError("duplicate_reviewed_event_id")
            if kind=="dividend":
                day=date.fromisoformat(e["record_date"])
                if dec(e["per_share"])<0 or e["approved"] is not True:
                    raise ValueError("dividend_approval")
                if e.get("trade_cutoff_at"):
                    cut=timestamp(e["trade_cutoff_at"])
                    if cut.astimezone(MOSCOW).date()>day or e.get("settlement_cutoff_verified") is not True:
                        raise ValueError("cutoff_unverified")
                if e.get("paid_at"):
                    paid=timestamp(e["paid_at"])
                    if (paid.astimezone(MOSCOW).date()<day or e.get("payment_confirmed") is not True
                            or (e.get("trade_cutoff_at") and paid<timestamp(e["trade_cutoff_at"]))):
                        raise ValueError("payment_unverified")
            elif kind=="split":
                if min(dec(e["old_ratio"]),dec(e["new_ratio"]))<=0:
                    raise ValueError("split_ratio")
                timestamp(e["effective_at"])
                if e.get("effective_instant_verified") is not True:
                    raise ValueError("split_instant_unverified")
            else:
                timestamp(e["effective_at"])
                if e.get("same_share_class_verified") is not True or min(dec(e["shares_before"]),dec(e["shares_after"]))<=0:
                    raise ValueError("issuance_share_basis")
            seen.add(ident); out.append(dict(e))
        except (KeyError,ValueError,TypeError,ArithmeticError) as exc:
            issues.append(dict(kind="invalid_reviewed_event",id=e.get("id"),reason=str(exc)))
    return out


def replay(book, observed, events, issues):
    """Reconstruct positions/avg and gross closed P&L from signed fills and exact splits."""
    timeline=[]; ids=set(); quotes=set(); prior=None
    for f in book["fills"]:
        at=timestamp(f["at"]); quote=timestamp(f["quote"])
        if prior is not None and at<prior: raise ValueError("unordered_fills")
        prior=at
        if at>observed or quote>at or f.get("execution_allowed") is not False:
            raise ValueError("invalid_fill_time_or_execution")
        if f["id"] in ids or (f["ticker"],quote) in quotes:
            raise ValueError("duplicate_fill_or_quote")
        ids.add(f["id"]); quotes.add((f["ticker"],quote))
        timeline.append((at,1,f))
    for e in events:
        if (e["kind"]=="split" and timestamp(e["effective_at"])<=observed
                and e.get("split_execution_confirmed") is True):
            timeline.append((timestamp(e["effective_at"]),0,e))
    # A same-instant fill/split has unknown ordering; don't claim exact returns.
    split_at={(at,e["ticker"]) for at,k,e in timeline if k==0}
    ambiguous={e["ticker"] for at,k,e in timeline if k==1 and (at,e["ticker"]) in split_at}
    for t in sorted(ambiguous): issues.append(dict(kind="split_fill_order_ambiguous",ticker=t))
    positions={}; flows=defaultdict(list); realized=fee_total=notional=turnover=closed_borrow=D(0)
    missing_borrow=[]; applied=[]; close_count=0; legacy=0; fee_mismatch=[]
    for at,k,row in sorted(timeline,key=lambda x:(x[0],x[1])):
        t=row["ticker"]; old,avg=positions.get(t,(D(0),D(0)))
        if k==0:
            ratio=dec(row["new_ratio"])/dec(row["old_ratio"])
            new=old*ratio
            if t in ambiguous or new!=new.to_integral_value():
                issues.append(dict(kind="split_fractional_or_ambiguous_basis",ticker=t,id=row["id"]))
                ambiguous.add(t); continue
            if old:
                positions[t]=(new,avg/ratio)
                flows[t].append((at,new))
            applied.append(dict(ticker=t,id=row["id"],before=str(old),after=str(new)))
            continue
        qty,price,fee=map(dec,(row["qty"],row["price"],row["fee"]))
        if qty==0 or qty!=qty.to_integral_value() or price<=0 or fee<0:
            raise ValueError("invalid_fill")
        cost=abs(qty)*price
        expected_fee=(cost*D(".0028")).quantize(D(".01"),rounding=ROUND_CEILING) if qty<0 else D(0)
        if abs(fee-expected_fee)>TOL:
            fee_mismatch.append(dict(id=row["id"],ticker=t,booked=str(fee),tariff_model=str(expected_fee)))
        fee_total+=fee; turnover+=cost; notional+=qty*price
        inferred="open" if not old or old*qty>0 else "close"
        if row.get("action") is None: legacy+=1
        elif row["action"]!=inferred and t not in ambiguous:
            issues.append(dict(kind="fill_action_vs_signed_lifecycle",ticker=t,id=row["id"]))
        if inferred=="close":
            if abs(qty)>abs(old):
                issues.append(dict(kind="crossing_fill_basis_unknown",ticker=t,id=row["id"]))
                ambiguous.add(t)
            else:
                realized+=(price-avg)*(-qty)
            if old<0:
                if row.get("borrow_cost") is None:
                    missing_borrow.append(row["id"])
                else:
                    charge=dec(row["borrow_cost"])
                    if charge<0: raise ValueError("negative_borrow")
                    closed_borrow+=charge
            if old+qty==0: close_count+=1
            if old+qty: positions[t]=(old+qty,avg)
            else: positions.pop(t,None)
        else:
            positions[t]=(old+qty,(abs(old)*avg+cost)/abs(old+qty))
        flows[t].append((at,positions.get(t,(D(0),D(0)))[0]))
    return dict(positions=positions, flows=flows, gross_closed=realized, fee_total=fee_total,
                signed_notional=notional, turnover=turnover, closed_borrow=closed_borrow,
                missing_closed_borrow=missing_borrow, applied_splits=applied, ambiguous=ambiguous,
                close_count=close_count,legacy_fill_actions=legacy,fee_mismatch=fee_mismatch)


def calendar_rows(calendar, book, observed, previous, ledger, issues):
    # The calendar request follows the paper observation. Use its own collection
    # time; cached rows must not be >12 hours old or implausibly future.
    ctime=timestamp(calendar["at"]); rows=calendar.get("rows", {})
    if not 0 <= (ctime-observed).total_seconds() <= 3600:
        issues.append(dict(kind="calendar_snapshot_time_mismatch"))
        rows={}
    current={}; complete=[]
    for t in sorted(book["positions"]):
        row=rows.get(t,{})
        try:
            checked=timestamp(row["checked_at"])
            elapsed=(ctime-checked).total_seconds()
            if not -3600 <= elapsed <= FUTURE_CALENDAR_FRESH_HOURS*3600 or row.get("complete") is not True:
                raise ValueError("calendar_stale_or_partial")
            if not all(isinstance(row[k],list) for k in ("dividends","splits")):
                raise ValueError("calendar_missing_lists")
            valid=True
            for key,kind in (("dividends","dividend"),("splits","split")):
                for x in row[key]:
                    try:
                        day=date.fromisoformat(x["date"])
                        if kind=="dividend":
                            val={"amount":str(dec(x["amount"]).normalize()),"currency":x["currency"]}
                            if dec(x["amount"])<0: raise ValueError("negative_dividend")
                        else:
                            if min(dec(x["old_ratio"]),dec(x["new_ratio"]))<=0: raise ValueError("split_ratio")
                            val={k:str(dec(x[k]).normalize()) for k in ("old_ratio","new_ratio")}
                        ident=f"{t}|{kind}|{day.isoformat()}"
                        if ident in current:
                            old=current[ident]
                            old["calendar_conflict"]=old["calendar_conflict"] or old["value"]!=val
                            old["duplicate_rows"]+=1
                            issues.append(dict(kind="duplicate_or_conflicting_calendar_row",ticker=t,id=ident))
                            valid=False
                            continue
                        current[ident]=dict(ticker=t, kind=kind, calendar_date=day.isoformat(),value=val,
                                            last_seen_at=checked.isoformat(),calendar_conflict=False,duplicate_rows=0)
                    except (KeyError,TypeError,ValueError,ArithmeticError) as exc:
                        valid=False; issues.append(dict(kind="invalid_calendar_event",ticker=t,reason=str(exc)))
            if valid: complete.append(t)
        except (KeyError,TypeError,ValueError,ArithmeticError):
            issues.append(dict(kind="missing_stale_or_incomplete_future_calendar",ticker=t))
    if previous:
        require_paper(previous)
        if previous.get("schema_version")!=1: raise ValueError("previous_schema")
        if previous.get("ledger")==ledger:
            if timestamp(previous["source_observed_at"])>observed: raise ValueError("out_of_order")
            for ident,old in previous.get("tracked_events",{}).items():
                if ident in current:
                    if old["value"]!=current[ident]["value"]:
                        current[ident]["calendar_conflict"]=True
                        issues.append(dict(kind="calendar_value_revision_needs_primary_review",id=ident))
                else:
                    current[ident]={**old,"missing_from_current_calendar":True}
    today=observed.astimezone(MOSCOW).date()
    for ident,row in current.items():
        day=date.fromisoformat(row["calendar_date"])
        if row.get("missing_from_current_calendar") and day>=today:
            status="disappeared_from_calendar_verify_not_cancelled"
        elif day<today:
            status="date_passed_verify_not_paid_or_effective"
        else:
            status="scheduled_date_only"
        if row["calendar_conflict"]: status="conflicting_calendar_evidence"
        row["status"]=status
        row["conditional_current_gross_rub"]=None
        if (row["kind"]=="dividend" and row["ticker"] in complete and status=="scheduled_date_only"
                and row["value"]["currency"]=="RUB"):
            row["conditional_current_gross_rub"]=str(dec(book["positions"][row["ticker"]]["qty"])*dec(row["value"]["amount"]))
    return current, complete, ctime


def audit(paper,journal,risk,reviewed=None,previous=None,source_run=None):
    require_paper(paper,journal,risk)
    b=paper["book"]; observed=timestamp(paper["observed_at"])
    if timestamp(b["last"])!=observed or timestamp(risk["source_observed_at"])!=observed:
        raise ValueError("mixed_snapshot")
    ledger=b["fills"][0]["id"] if b["fills"] else None
    issues=[]; diffs=[]; issuer_keys={}
    if previous:
        require_paper(previous)
        if previous.get("ledger")==ledger:
            issuer_keys=dict(previous.get("issuer_keys",{}))
    for ticker,position in b["positions"].items():
        issuer=position.get("issuer")
        if not issuer or (ticker in issuer_keys and issuer_keys[ticker]!=issuer):
            issues.append(dict(kind="issuer_identity_missing_or_changed",ticker=ticker))
            issuer_keys.pop(ticker,None)
        else:
            issuer_keys[ticker]=issuer
    events=normalized_events(reviewed,observed,issuer_keys,issues)
    r=replay(b,observed,events,issues)
    tracked,complete,ctime=calendar_rows(risk["calendar"],b,observed,previous,ledger,issues)
    review_rows=[]; booked_dividends={k:dec(v) for k,v in b["dividends"].items()}
    accounted_ids=set(); split_review=set(r["ambiguous"])
    split_review.update(e["ticker"] for e in events if e["kind"]=="split"
                        and timestamp(e["effective_at"])<=observed and e.get("split_execution_confirmed") is not True)
    for row in tracked.values():
        if row["kind"]=="split":
            if not any(e["kind"]=="split" and e["ticker"]==row["ticker"]
                       and timestamp(e["effective_at"]).astimezone(MOSCOW).date().isoformat()==row["calendar_date"]
                       and dec(e["old_ratio"])==dec(row["value"]["old_ratio"])
                       and dec(e["new_ratio"])==dec(row["value"]["new_ratio"])
                       and (timestamp(e["effective_at"])>observed or e.get("split_execution_confirmed") is True)
                       for e in events):
                split_review.add(row["ticker"])
        elif row["status"]!="scheduled_date_only":
            issues.append(dict(kind="calendar_date_or_value_needs_primary_review",ticker=row["ticker"],status=row["status"]))
    for e in events:
        t=e["ticker"]; kind=e["kind"]
        row=dict(id=e["id"],ticker=t,issuer_key=e["issuer_key"],kind=kind,source_url=e["source_url"],
                 source_sha256=e["source_sha256"],publication_date=e["published_date"],
                 evidence_status="reviewed_packet_not_independently_authenticated_by_runner")
        if kind=="dividend":
            row.update(record_date=e["record_date"],amount_per_share=e["per_share"],currency=e["currency"],
                       entitlement_qty=None,expected_gross_rub=None,booked_cash_rub=None,
                       status="approved_no_verified_settlement_cutoff_or_payment")
            k=f"{t}|dividend|{e['record_date']}"
            match=tracked.get(k)
            if match:
                match["reviewed_decision_id"]=e["id"]
                if dec(match["value"]["amount"])!=dec(e["per_share"]) or match["value"]["currency"]!=e["currency"]:
                    issues.append(dict(kind="primary_vs_calendar_dividend_mismatch",ticker=t,id=e["id"]))
            cutoff=timestamp(e["trade_cutoff_at"]) if e.get("trade_cutoff_at") else None
            paid=timestamp(e["paid_at"]) if e.get("paid_at") else None
            if cutoff and cutoff<=observed and t not in split_review and e["currency"]=="RUB":
                qty=next((q for at,q in reversed(r["flows"].get(t,[])) if at<=cutoff),D(0))
                row["entitlement_qty"]=str(qty)
                row["expected_gross_rub"]=str(qty*dec(e["per_share"]))
                row["status"]="modeled_entitlement_payment_unverified"
                if paid and paid<=observed:
                    # Only compare to book on a verified settlement cutoff and
                    # explicit payment evidence. Actual short charge/tax terms
                    # still need confirmation before attributing net cash.
                    row["status"]="verified_cutoff_payment_packet_compare_paper_gross"
                    amt=dec(row["expected_gross_rub"]); booked=booked_dividends.get(e["id"])
                    if booked is None and amt!=0: issues.append(dict(kind="paid_event_missing_from_paper_book",id=e["id"],expected_gross_rub=str(amt)))
                    elif booked is not None: check_diff("dividend:"+e["id"],amt,booked,diffs)
                    row["booked_cash_rub"]=str(booked) if booked is not None else None
                    accounted_ids.add(e["id"])
        elif kind=="split":
            row["effective_at"]=e["effective_at"]
            row["ratio"]=str(dec(e["new_ratio"])/dec(e["old_ratio"]))
            if timestamp(e["effective_at"])>observed:
                row["status"]="future_split_no_quantity_change"
            elif e.get("split_execution_confirmed") is True:
                row["status"]="exact_split_replay_review"
            else:
                row["status"]="scheduled_split_date_passed_execution_unverified"
                split_review.add(t)
        else:
            before,after=dec(e["shares_before"]),dec(e["shares_after"])
            row.update(effective_at=e["effective_at"],shares_before=str(before),shares_after=str(after),
                       share_count_change_pct=str((after/before-1)*100),
                       relative_ownership_dilution_pct_if_no_subscription=str((1-before/after)*100) if after>before else None,
                       status="source_backed_share_class_change_no_implied_position_or_price_change")
        review_rows.append(row)
    for ident in sorted(set(booked_dividends)-accounted_ids):
        issues.append(dict(kind="booked_dividend_without_verified_cutoff_payment_packet",id=ident))
    # A confirmed historical split replay can expose quantity and basis breaks.
    # Unconfirmed history means this is an accounting check, not adjusted return.
    for t in sorted(set(r["positions"])|set(b["positions"])):
        q,avg=r["positions"].get(t,(D(0),D(0))); p=b["positions"].get(t,{})
        check_diff("qty:"+t,q,dec(p.get("qty",0)),diffs)
        if q and p: check_diff("avg:"+t,avg,dec(p["avg"]),diffs)
        if any(x["check"] in ("qty:"+t,"avg:"+t) for x in diffs): split_review.add(t)
    booked_broker,booked_exchange,booked_borrow=map(dec,(b["broker"],b["exchange"],b["borrow"]))
    if min(booked_broker,booked_exchange,booked_borrow)<0: raise ValueError("negative_book_cost")
    checks=(
       ("broker_from_fills",r["fee_total"],booked_broker),("turnover_from_fills",r["turnover"],dec(b["turnover"])),
       ("gross_closed_from_replay",r["gross_closed"],dec(b["gross_realized"])),
       ("cash_from_fills_and_costs",dec(b["initial"])-r["signed_notional"]-booked_broker-booked_exchange-booked_borrow+sum(booked_dividends.values(),D(0)),dec(b["cash"])),
       ("equity_from_book_marks",dec(b["cash"])+sum((dec(p["qty"])*dec(p["mark"]) for p in b["positions"].values()),D(0)),dec(b["equity"])))
    for name,expected,actual in checks: check_diff(name,expected,actual,diffs)
    open_borrow=D(0); missing_open=[]
    for t,p in b["positions"].items():
        if dec(p["qty"])<0 and "borrow_accrued" not in p: missing_open.append(t)
        elif dec(p["qty"])<0:
            v=dec(p["borrow_accrued"])
            if v<0: raise ValueError("negative_borrow")
            open_borrow+=v
    if missing_open or r["missing_closed_borrow"]:
        issues.append(dict(kind="borrow_history_incomplete",open=missing_open,closed_fill_ids=r["missing_closed_borrow"]))
    else:
        check_diff("borrow_from_open_and_closed_positions",open_borrow+r["closed_borrow"],booked_borrow,diffs)
    journal_borrow=D(0); journal_missing=[]
    for key in ("open_positions","closed_trades"):
        for x in journal[key]:
            if x["direction"]=="SHORT":
                if "borrow_cost" not in x: journal_missing.append(x["ticker"])
                else: journal_borrow+=dec(x["borrow_cost"])
    if journal_missing: issues.append(dict(kind="journal_borrow_incomplete",tickers=journal_missing))
    else: check_diff("borrow_from_journal",journal_borrow,booked_borrow,diffs)
    check_diff("closed_count_from_replay",D(r["close_count"]),D(len(journal["closed_trades"])),diffs)
    cost=risk["costs"]
    adjusted=dec(b["equity"])-dec(cost["additional_broker"])-dec(cost["additional_exchange"])
    liquidation=adjusted-dec(cost["estimated_exit_broker"])-dec(cost["estimated_exit_exchange"])
    check_diff("cost_adjusted_equity",adjusted,dec(cost["cost_adjusted_equity"]),diffs)
    check_diff("liquidation_equity_estimate",liquidation,dec(cost["liquidation_equity_estimate"]),diffs)
    if r["fee_mismatch"]: issues.append(dict(kind="fee_vs_current_paper_tariff_model",fills=r["fee_mismatch"]))
    issuance={e["ticker"] for e in events if e["kind"]=="issuance"}
    return dict(schema_version=1,research_only=True,trading_enabled=False,source_observed_at=observed.isoformat(),
                source_run=source_run,ledger=ledger,issuer_keys=issuer_keys,input_sha256={k:digest(x) for k,x in
                    (("paper",paper),("journal",journal),("risk",risk),("reviewed",reviewed))},
                accounting=dict(replay_fill_count=len(b["fills"]),legacy_fill_action_inferred_count=r["legacy_fill_actions"],
                    cash_rub=b["cash"],booked_dividends_net_signed_rub=str(sum(booked_dividends.values(),D(0))),
                    booked_broker_rub=str(booked_broker),booked_exchange_rub=str(booked_exchange),
                    booked_borrow_rub=str(booked_borrow),open_short_borrow_rub=str(open_borrow),
                    closed_short_borrow_rub=str(r["closed_borrow"]),journal_borrow_rub=str(journal_borrow),
                    model_borrow_apr=b.get("short_apr_assumption"),actual_broker_borrow_verified=False,
                    gross_closed_replayed_rub=str(r["gross_closed"]),cost_adjusted_pnl_rub=str(adjusted-dec(b["initial"])),
                    liquidation_pnl_estimate_rub=str(liquidation-dec(b["initial"])),differences=diffs,
                    arithmetic_reconciled=not diffs,corporate_cash_history_verified=False,borrow_reconciled=not missing_open and not r["missing_closed_borrow"]
                    and not journal_missing and not any("borrow" in x["check"] for x in diffs)),
                calendar=dict(source=risk["calendar"]["source"],collected_at=ctime.isoformat(),
                    covered_current_positions=len(complete),total_current_positions=len(b["positions"]),
                    future_only=True,historical_event_coverage_verified=False,issuance_coverage_verified=False,
                    current_tickers_without_source_backed_issuance_event=sorted(set(b["positions"])-issuance)),
                tracked_events=tracked,reviewed_events=review_rows,applied_split_replay=r["applied_splits"],
                split_basis_review_required_tickers=sorted(split_review),
                unadjusted_return_comparison_allowed=False,issues=issues,
                limitations=["calendar_date_not_verified_cutoff_or_payment","no_booking_or_order_changes",
                    "no_historical_events_or_issuance_exhaustiveness_claim",
                    "conditional_gross_not_cash_received_or_tax_adjusted",
                    "borrow_actual_rate_and_availability_unverified",
                    "split_return_needs_verified_historical_share_basis_and_adjusted_prices"])


def run(root,output,reviewed=None,previous=None,source_run=None):
    def load(name): return json.loads((root/name).read_text())
    def optional(p): return json.loads(p.read_text()) if p and p.is_file() else None
    result=audit(load("experimental-paper.json"),load("experimental-trade-journal.json"),
                 load("portfolio-risk-cost.json"),optional(reviewed),optional(previous),source_run)
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    a=result["accounting"]; c=result["calendar"]
    print("CORPORATE ACCOUNTING",a["replay_fill_count"],a["arithmetic_reconciled"],a["borrow_reconciled"],
          a["booked_dividends_net_signed_rub"],a["booked_borrow_rub"])
    print("FUTURE CALENDAR",c["covered_current_positions"],c["total_current_positions"],
          len(result["tracked_events"]),"reviewed",len(result["reviewed_events"]),"historical coverage unknown")
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--reviewed",type=Path)
    p.add_argument("--previous",type=Path)
    p.add_argument("--source-run")
    x=p.parse_args()
    run(x.root,x.output,x.reviewed,x.previous,x.source_run)
