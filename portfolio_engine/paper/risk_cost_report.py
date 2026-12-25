"""Research-only expense, decision and risk audit; never modifies the paper ledger."""
from collections import Counter, defaultdict
from datetime import datetime, date, timezone
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path
from urllib.parse import urlencode
from time import monotonic, sleep
import argparse
import json

from .experimental import require_paper
from ..execution.finam_readonly import FinamReadOnlyClient

TARIFF_SOURCE="https://broker.finam.ru/landing/tariffs-n1-dolgosrochniy/"
EXCHANGE_SOURCE="https://www.moex.com/s1197"
CORPORATE_SOURCE="https://api.finam.ru/docs/rest/"


def dec(x):
    v=D(str(x))
    if not v.is_finite(): raise ValueError("nonfinite")
    return v


def fee(value, rate, floor=D(0)):
    return max(floor,(value*rate).quantize(D(".01"),rounding=ROUND_CEILING))


def exchange_est(value):
    # T+ continuous market taker case; rounded up each component, not a broker statement.
    return fee(value,D(".0001725"),D(".01"))+fee(value,D(".0001275"),D(".01"))


def audit(paper,journal):
    require_paper(paper);require_paper(journal)
    b=paper["book"]
    equity, initial, cash=map(dec,(b["equity"],b["initial"],b["cash"]))
    if min(equity,initial)<=0: raise ValueError("equity")
    exchange_est_total=broker_est=D(0)
    for f in b["fills"]:
        qty,price=dec(f["qty"]),dec(f["price"])
        if not qty or price<=0: raise ValueError("fill")
        value=abs(qty)*price
        exchange_est_total+=exchange_est(value)
        if qty<0: broker_est+=fee(value,D(".0028"))
    booked_exchange=dec(b["exchange"])
    booked_broker=dec(b["broker"])
    incremental=max(D(0),exchange_est_total-booked_exchange)
    extra_broker=max(D(0),broker_est-booked_broker)
    accrued_equity=equity-incremental-extra_broker
    liq_broker=liq_exchange=long=short=D(0)
    issuers=defaultdict(lambda:D(0))
    sectors=defaultdict(lambda:D(0))
    pos=b["positions"]
    for t,p in pos.items():
        qty,mark=dec(p["qty"]),dec(p["mark"])
        if not qty or mark<=0: raise ValueError("position")
        value=abs(qty)*mark
        (issuers)[str(p.get("issuer") or "unknown")]+=value
        sectors[str(p.get("sector") or "unknown")]+=value
        liq_exchange+=exchange_est(value)
        if qty>0:
            liq_broker+=fee(value,D(".0028"));long+=value
        else: short+=value
    liquidation=accrued_equity-liq_broker-liq_exchange
    costs=dict(tariff="Долгосрочный портфель",tariff_source=TARIFF_SOURCE,exchange_source=EXCHANGE_SOURCE,
               verified_public_as_of="2026-12-24",buy_broker_pct="0",sell_broker_pct="0.28",
               securities_margin_public_apr_pct="13",exchange_taker_pct_each_side="0.03",
               booked_broker=str(booked_broker),booked_borrow=str(dec(b["borrow"])),booked_exchange=str(booked_exchange),
               estimated_exchange_total=str(exchange_est_total),additional_exchange=str(incremental),
               additional_broker=str(extra_broker),cost_adjusted_equity=str(accrued_equity),
               cost_adjusted_pnl=str(accrued_equity-initial),estimated_exit_broker=str(liq_broker),
               estimated_exit_exchange=str(liq_exchange),liquidation_equity_estimate=str(liquidation),
               liquidation_pnl_estimate=str(liquidation-initial),
               short_daily_cost_13pct_estimate=str((short*D(".13")/365).quantize(D(".01"))),
               limitations=["taker_estimate_not_actual_broker_statement","borrow_availability_and_actual_rate_unverified",
                            "corporate_events_tax_and_extra_slippage_not_included"])
    def pct(v):return str(v/equity*100)
    sort=lambda d:[dict(name=k,pct=pct(v)) for k,v in sorted(d.items(),key=lambda x:(-x[1],x[0]))]
    exposure=dict(gross_pct=pct(long+short),long_pct=pct(long),short_pct=pct(short),
                  net_pct=pct(long-short),cash=str(cash),available_cash=str(dec(b.get("available_cash",cash))),
                  reserved_cash=str(dec(b.get("short_reserved_cash",0))),
                  current_drawdown_pct=str(min(D(0),dec(b.get("drawdown",0)))*100),
                  drawdown_provisional=b.get("valuation_complete") is not True,
                  max_drawdown_pct=str(dec(b.get("max_drawdown",0))*100),
                  stale_count=len(b.get("stale_marks",[])),valuation_complete=b.get("valuation_complete") is True,
                  issuer_exposure=sort(issuers),sector_exposure=sort(sectors),
                  issuer_above_10pct=[k for k,v in issuers.items() if v/equity>D(".10")],
                  sector_above_25pct=[k for k,v in sectors.items() if k!="unknown" and v/equity>D(".25")],
                  reserve_deficit=b.get("reserve_deficit") is True,
                  thresholds_are_reporting_only=True)
    by_direction={}
    for direction in ("LONG","SHORT"):
        active=[p for p in journal["open_positions"] if p["direction"]==direction]
        fresh=[p for p in active if p.get("mark_fresh") is True]
        closed=[p for p in journal["closed_trades"] if p["direction"]==direction]
        wins=sum(dec(p["net_pnl"])>0 for p in closed)
        by_direction[direction]=dict(open_count=len(active),fresh_open=len(fresh),
             indicative_profitable_open=sum(dec(p["net_pnl"])>0 for p in fresh),
             closed_count=len(closed),closed_wins=wins,
             closed_win_pct=str(D(wins)/len(closed)*100) if closed else None,
             closed_net_pnl=str(sum((dec(p["net_pnl"]) for p in closed),D(0))))
    decisions=paper.get("decisions",[])
    return dict(research_only=True,trading_enabled=False,source_observed_at=paper["observed_at"],
                costs=costs,risk=exposure,decision_audit=dict(by_direction=by_direction,
                statuses=dict(Counter(x["status"] for x in decisions)),
                blockers=dict(Counter(y for x in decisions for y in x.get("blockers",[]))),
                close_reasons=dict(Counter(x.get("exit_reason","unknown") for x in journal["closed_trades"])),
                open_marks_are_not_closed_outcomes=True))


def parse_calendar(payload, key, symbol):
    pagination=payload.get("pagination")
    if not isinstance(pagination,dict) or pagination.get("has_next") is True:
        raise ValueError("unverified_or_paginated_calendar")
    if payload.get("symbol",symbol)!=symbol:
        raise ValueError("identity")
    events=payload.get(key,[] if pagination.get("total")==0 else None)
    if not isinstance(events,list):
        raise ValueError("missing_events")
    if type(pagination.get("total")) is int and pagination["total"]!=len(events):
        raise ValueError("incomplete_calendar")
    out=[]
    for event in events:
        parts=event["date" if key=="dividends" else "exec_date"]
        stamp=date(parts["year"],parts["month"],parts["day"]).isoformat()
        if key=="dividends":
            amount=dec(event["amount"]["value"])
            if amount<0: raise ValueError("amount")
            out.append(dict(date=stamp,amount=str(amount),currency=str(event["currency"])))
        else:
            old,new=dec(event["old_ratio"]["value"]),dec(event["new_ratio"]["value"])
            if min(old,new)<=0: raise ValueError("split_ratio")
            out.append(dict(date=stamp,old_ratio=str(old),new_ratio=str(new)))
    return out


def calendar(book, cached=None, max_requests=100, max_seconds=100):
    now=datetime.now(timezone.utc)
    prior=(cached or {}).get("calendar",{}).get("rows",{})
    rows={}
    pending=[]
    for t,p in sorted(book["positions"].items(),key=lambda kv:(kv[1]["qty"]>0,kv[0])):
        old=prior.get(t,{})
        try:
            age=(now-datetime.fromisoformat(old["checked_at"])).total_seconds()
            fresh=0<=age<=12*3600 and old["complete"] is True
        except (KeyError,ValueError,TypeError):
            fresh=False
        if fresh: rows[t]=old
        else: pending.append(t)
    count=0
    if pending:
        try:
            client=FinamReadOnlyClient.from_env()
            client._timeout=3
            session=client.authenticate()
            start=monotonic()
            for ticker in pending:
                if count+2>max_requests or monotonic()-start>max_seconds: break
                symbol=ticker+"@MISX"
                item=dict(checked_at=datetime.now(timezone.utc).isoformat(),complete=False)
                for key,path in (("dividends","/v1/future-dividends"),("splits","/v1/splits/future")):
                    try:
                        count+=1
                        payload=client._request("GET",path+"?"+urlencode({"symbol":symbol,"sort_direction":"ASC","limit":50,"offset":0}),token=session.access_token)
                        item[key]=parse_calendar(payload,key,symbol)
                    except Exception as exc:
                        item[key+"_error"]=type(exc).__name__
                    sleep(.32)
                item["complete"]="dividends" in item and "splits" in item
                rows[ticker]=item
        except Exception as exc:
            print("CORPORATE CALENDAR",type(exc).__name__)
    covered=sum(x.get("complete") is True for x in rows.values())
    return dict(at=now.isoformat(),covered=covered,total=len(book["positions"]),requests=count,
                source=CORPORATE_SOURCE,rows=rows,unmodeled_corporate_actions=True,
                note="Future calendar only; date is not verified entitlement, no cash or quantity changes")


def run(root,previous_root):
    def load(name):return json.loads((root/name).read_text())
    paper,journal=load("experimental-paper.json"),load("experimental-trade-journal.json")
    report=audit(paper,journal)
    previous={}
    path=previous_root/"portfolio-risk-cost.json"
    if path.is_file():
        previous=json.loads(path.read_text())
        require_paper(previous)
    report["calendar"]=calendar(paper["book"],previous)
    (root/"portfolio-risk-cost.json").write_text(json.dumps(report,ensure_ascii=False,allow_nan=False))
    c,r,e=report["costs"],report["risk"],report["calendar"]
    print("COST AUDIT",c["additional_exchange"],c["cost_adjusted_pnl"],c["liquidation_pnl_estimate"])
    print("RISK AUDIT",r["gross_pct"],r["long_pct"],r["short_pct"],r["stale_count"])
    print("CORPORATE COVERAGE",e["covered"],e["total"],e["requests"],"event_rows",
          sum(len(x.get("dividends",[]))+len(x.get("splits",[])) for x in e["rows"].values()))
    print("DECISION AUDIT",report["decision_audit"]["by_direction"])
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--previous",type=Path,default=Path("previous-paper"))
    a=p.parse_args()
    run(a.root,a.previous)
