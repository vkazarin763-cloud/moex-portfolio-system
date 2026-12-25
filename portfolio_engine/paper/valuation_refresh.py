"""Independent read-only valuation of the last successful virtual portfolio.

No model inference, order intent, account holdings, or change to the ledger.
Keep the original ledger timestamp separate from the quote observation.
"""
import argparse
from datetime import datetime, timezone
from decimal import Decimal as D
import json
from pathlib import Path
import re
from time import monotonic, sleep

from .experimental import require_paper, quote_at
from .quality_report import top_of_book
from .risk_cost_report import exchange_est, fee
from ..execution.finam_readonly import FinamReadOnlyClient, _decimal


def quote_row(payload, symbol):
    q=payload["quote"]
    if payload.get("symbol")!=symbol or q.get("symbol",symbol)!=symbol:
        raise ValueError("quote_identity")
    stamp=datetime.fromisoformat(q["timestamp"].replace("Z","+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("quote_timestamp")
    side_times=[]
    for field in ("bid_time","ask_time"):
        if q.get(field):
            t=datetime.fromisoformat(q[field].replace("Z","+00:00"))
            if t.tzinfo is None: raise ValueError("side_timestamp")
            side_times.append(t)
    bid,ask=(_decimal(q.get(k)) for k in ("bid","ask"))
    if bid is None or ask is None or not all(v.is_finite() and v>0 for v in (bid,ask)):
        raise ValueError("invalid_quote")
    # Even if only one side timestamp is available, never label the mark
    # newer than that side. The source tag preserves the limitation.
    return dict(bid=str(bid),ask=str(ask),timestamp=min([stamp]+side_times).isoformat(),
                newest_timestamp=max([stamp]+side_times).isoformat(),
                timestamp_basis="both_quote_sides" if len(side_times)==2 else "quote_timestamp_or_partial_sides")


def evaluate(paper, source_run, normal, fallback, now):
    require_paper(paper)
    book=paper["book"]
    observed=datetime.fromisoformat(paper["observed_at"])
    if observed.tzinfo is None or observed>now or type(source_run) is not int or source_run<=0:
        raise ValueError("source_identity")
    positions=book["positions"]
    marks, missing={},{}
    for ticker,p in sorted(positions.items()):
        qty=p["qty"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}",ticker) or type(qty) is not int or qty==0:
            raise ValueError("invalid_position")
        for source,row in (("finam_quote",normal.get(ticker,{})),("finam_orderbook",fallback.get(ticker,{}))):
            q=quote_at(row,now)
            if q is None: continue
            try:
                stamp=datetime.fromisoformat(q[2])
                latest=datetime.fromisoformat(row.get("newest_timestamp",q[2]))
                old=datetime.fromisoformat(p["mark_at"])
                if latest>now or stamp<old: continue
                price=q[0] if qty>0 else q[1]
                if stamp==old and price!=D(p["mark"]): continue
            except (TypeError,ValueError,KeyError,ArithmeticError):
                continue
            marks[ticker]=dict(price=str(price),at=q[2],source=source,
                               timestamp_basis=row.get("timestamp_basis", "best_level_source_times"))
            break
        if ticker not in marks:
            missing[ticker]=normal.get(ticker,{}).get("error","invalid_stale_or_wide_quote")
    totals=None
    if len(marks)==len(positions):
        equity=D(book["cash"])+sum(D(p["qty"])*D(marks[t]["price"]) for t,p in positions.items())
        initial=D(book["initial"])
        entry_exchange=sum((exchange_est(abs(D(f["qty"]))*D(f["price"])) for f in book["fills"]),D(0))
        additional_exchange=max(D(0),entry_exchange-D(book["exchange"]))
        future_broker=sum((fee(D(p["qty"])*D(marks[t]["price"]),D(".0028")) for t,p in positions.items() if p["qty"]>0),D(0))
        future_exchange=sum((exchange_est(abs(D(p["qty"]))*D(marks[t]["price"])) for t,p in positions.items()),D(0))
        totals=dict(model_equity=str(equity),model_pnl=str(equity-initial),
                    additional_exchange=str(additional_exchange),exit_broker=str(future_broker),
                    exit_exchange=str(future_exchange),
                    indicative_liquidation_pnl=str(equity-initial-additional_exchange-future_broker-future_exchange))
    return dict(research_only=True,trading_enabled=False,source_run_id=source_run,
                source_observed_at=observed.isoformat(),valuation_at=now.isoformat(),
                count=len(marks),total=len(positions),complete=len(marks)==len(positions),
                marks=marks,missing=missing,totals=totals,execution_allowed=False,
                limitations=["unchanged_virtual_holdings_and_cash","strict_quote_age_and_spread",
                             "borrow_as_of_source_ledger","exchange_cost_model_not_broker_statement",
                             "no_tax_or_additional_slippage"])


def collect(paper, source_run, max_requests=80, budget=90):
    require_paper(paper)
    positions=paper["book"]["positions"]
    if not 0<=max_requests<=100 or budget<=0: raise ValueError("budget")
    for t in positions:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}",t): raise ValueError("ticker")
    normal,fallback={},{}
    if not positions: return evaluate(paper,source_run,normal,fallback,datetime.now(timezone.utc))
    requests=0
    started=monotonic()
    try:
        client=FinamReadOnlyClient.from_env()
        client._timeout=3
        session=client.authenticate()
        # Value shorts first; no additional quote requests for unopened candidates.
        ordered=sorted(positions,key=lambda t:(positions[t]["qty"]>0,t))
        for t in ordered:
            if requests>=max_requests or monotonic()-started>=budget: break
            symbol=t+"@MISX"
            requests+=1
            try:
                normal[t]=quote_row(client._request("GET",f"/v1/instruments/{symbol}/quotes/latest",
                                                    token=session.access_token),symbol)
            except Exception as exc:
                normal[t]={"error":type(exc).__name__}
            sleep(.32)
        for t in ordered:
            if requests>=max_requests or monotonic()-started>=budget: break
            if quote_at(normal.get(t,{}),datetime.now(timezone.utc)) is not None: continue
            symbol=t+"@MISX"
            requests+=1
            try:
                fallback[t]=top_of_book(client._request("GET",f"/v1/instruments/{symbol}/orderbook",
                                                         token=session.access_token),symbol)
            except Exception as exc:
                fallback[t]={"error":type(exc).__name__}
            sleep(.32)
    except Exception as exc:
        print("MARK REFRESH AUTH",type(exc).__name__)
    report=evaluate(paper,source_run,normal,fallback,datetime.now(timezone.utc))
    report["requests"]=requests
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--paper",type=Path,required=True)
    p.add_argument("--source-run",type=int,required=True)
    p.add_argument("--output",type=Path,default=Path("portfolio-mark-refresh.json"))
    a=p.parse_args()
    result=collect(json.loads(a.paper.read_text()),a.source_run)
    a.output.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False))
    print("MARK REFRESH",result["count"],result["total"],result.get("requests",0),
          "totals",result["totals"],"missing",result["missing"])
