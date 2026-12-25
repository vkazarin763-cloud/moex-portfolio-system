"""Read-only portfolio valuation and benchmark diagnostics; never used for fills."""
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
from time import monotonic, sleep
import json
import os

from ..execution.finam_readonly import FinamReadOnlyClient, _decimal
from ..data.moex_iss import MoexISSClient, _rows
from .market import timestamp
from .experimental import quote_at, require_paper


INDEXES = ("IMOEX", "RGBITR")
MAX_INDEX_OFFSET = 1200  # public index snapshots can be delayed; report actual offset


def top_of_book(payload, symbol):
    """Use actual oldest best-level source timestamps, never HTTP receipt time."""
    if payload.get("symbol") != symbol:
        raise ValueError("identity")
    rows = payload["orderbook"]["rows"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty_book")
    sides = {"buy_size": [], "sell_size": []}
    for row in rows:
        if row.get("action") in ("ACTION_REMOVE", 1, "1"):
            raise ValueError("not_full_book")
        side = [s for s in sides if s in row]
        if len(side) != 1:
            raise ValueError("ambiguous_side")
        price, size = _decimal(row.get("price")), _decimal(row.get(side[0]))
        if price is None or size is None or not price.is_finite() or not size.is_finite() or price <= 0 or size <= 0:
            raise ValueError("invalid_book_level")
        stamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("invalid_source_timestamp")
        sides[side[0]].append((price, stamp))
    if not all(sides.values()):
        raise ValueError("one_sided_book")
    bid = max(x[0] for x in sides["buy_size"])
    ask = min(x[0] for x in sides["sell_size"])
    stamps = [s for p,s in sides["buy_size"] if p == bid] + [s for p,s in sides["sell_size"] if p == ask]
    return dict(bid=str(bid), ask=str(ask), timestamp=min(stamps).isoformat(),
                newest_timestamp=max(stamps).isoformat(), source="finam_orderbook")


def valuation(book, normal, fallback, now):
    marks, missing = {}, []
    for t,p in sorted(book["positions"].items()):
        result = quote_at(normal.get(t, {}), now)
        source = "finam_quote"
        if result is None:
            row = fallback.get(t, {})
            result = quote_at(row, now)
            if result is not None:
                try:
                    if datetime.fromisoformat(row["newest_timestamp"]) > now:
                        result = None
                except (KeyError, ValueError, TypeError):
                    result = None
            source = "finam_orderbook"
        if result is None:
            missing.append(t)
            continue
        bid, ask, stamp = result
        marks[t] = dict(price=str(bid if p["qty"] > 0 else ask), at=stamp, source=source)
    complete = not missing
    equity = str(D(book["cash"])+sum(D(str(book["positions"][t]["qty"]))*D(m["price"])
                                    for t,m in marks.items())) if complete else None
    return dict(at=now.isoformat(), complete=complete, marks=marks, missing=missing,
                count=len(marks), total=len(book["positions"]), equity=equity,
                book_snapshot_cash=True, execution_allowed=False)


def benchmarks(book, observed_at, indices, previous):
    """Compare actual model NAV from the first observed paired point, not inception."""
    observed = datetime.fromisoformat(observed_at)
    prior = previous.get("benchmarks", {})
    output = {}
    ledger = str(book["fills"][0]["id"]) if book.get("fills") else None
    equity = D(book["equity"])
    if not equity.is_finite() or equity <= 0:
        raise ValueError("invalid equity")
    for ticker in INDEXES:
        baseline = prior.get(ticker, {}).get("baseline")
        if not ledger or not isinstance(baseline, dict) or baseline.get("ledger") != ledger:
            baseline = None
        row = indices.get(ticker, {})
        try:
            price = D(str(row["price"]))
            stamp = datetime.fromisoformat(row["at"])
            offset = abs((observed-stamp).total_seconds())
            assert stamp.tzinfo and price.is_finite() and price > 0 and offset <= MAX_INDEX_OFFSET
        except (KeyError, ValueError, TypeError, ArithmeticError, AssertionError):
            output[ticker] = dict(baseline=baseline, status="index_unavailable")
            continue
        # A first observation can be provisional (stale holdings or delayed
        # index). Retain that history, but establish a genuinely comparable
        # baseline once both sides are complete and aligned. Otherwise the
        # first stale report permanently poisons all future comparisons.
        provisional = None
        paired_now = book.get("valuation_complete") is True and offset <= 120
        if baseline is not None and paired_now and not (
                baseline.get("valuation_complete") is True
                and baseline.get("offset_seconds", MAX_INDEX_OFFSET) <= 120):
            provisional = baseline
            baseline = None
        if baseline is None and ledger:
            baseline = dict(ledger=ledger, at=observed.isoformat(), index_at=stamp.isoformat(),
                            price=str(price), equity=str(equity),
                            valuation_complete=book.get("valuation_complete") is True,
                            offset_seconds=offset)
        if baseline is None:
            output[ticker] = dict(baseline=None, status="portfolio_not_started")
            continue
        base_equity, base_index = D(baseline["equity"]),D(baseline["price"])
        if not base_equity.is_finite() or not base_index.is_finite() or min(base_equity,base_index)<=0:
            raise ValueError("invalid benchmark baseline")
        model_return=(equity/base_equity-1)*100
        index_return=(price/base_index-1)*100
        output[ticker] = dict(baseline=baseline, status="indicative", at=observed.isoformat(),
            index_at=stamp.isoformat(), offset_seconds=offset, model_return_pct=str(model_return),
            index_return_pct=str(index_return), excess_pct_points=str(model_return-index_return),
            complete_marks=(baseline.get("valuation_complete") is True and book.get("valuation_complete") is True),
            synchronous=(max(offset,baseline.get("offset_seconds",MAX_INDEX_OFFSET))<=120),
            source="https://www.moex.com/ru/index/"+ticker)
        if provisional is not None:
            output[ticker]["prior_provisional_baseline"] = provisional
            output[ticker]["baseline_reset_reason"] = "first_complete_synchronous_observation"
        elif prior.get(ticker,{}).get("prior_provisional_baseline") and prior.get(ticker,{}).get("baseline")==baseline:
            output[ticker]["prior_provisional_baseline"] = prior[ticker]["prior_provisional_baseline"]
            output[ticker]["baseline_reset_reason"] = "first_complete_synchronous_observation"
    return output


def index_snapshot():
    client=MoexISSClient()
    ca=os.getenv("QUALITY_PUBLIC_CA")
    if ca:
        client.http.verify=ca
    data=client._get("engines/stock/markets/index/securities.json", {"iss.only":"marketdata"})
    return {r["SECID"]:dict(price=r.get("CURRENTVALUE"),at=timestamp(r))
            for r in _rows(data,"marketdata") if r.get("SECID") in INDEXES}


def run(root=Path("."), previous_root=None, max_fallback=15):
    def load(name): return json.loads((root/name).read_text())
    paper=load("experimental-paper.json")
    quotes=load("experimental-quotes.json")
    require_paper(paper)
    require_paper(quotes)
    book=paper["book"]
    now=datetime.now(timezone.utc)
    qmap=quotes["quotes"]
    stale=[t for t in book["positions"] if quote_at(qmap.get(t,{}),now) is None]
    fallback={}
    try:
        if stale:
            client=FinamReadOnlyClient.from_env()
            client._timeout=3
            session=client.authenticate()
            started=monotonic()
            for t in sorted(stale, key=lambda x:(book["positions"][x]["qty"]>0,x))[:max_fallback]:
                if monotonic()-started>45: break
                symbol=t+"@MISX"
                try:
                    raw=client._request("GET",f"/v1/instruments/{symbol}/orderbook",token=session.access_token)
                    fallback[t]=top_of_book(raw,symbol)
                except Exception as exc:
                    fallback[t]={"error":type(exc).__name__}
                sleep(.25)
    except Exception as exc:
        print("QUALITY FINAM",type(exc).__name__)
    try:
        indices=index_snapshot()
    except Exception as exc:
        print("QUALITY INDEX",type(exc).__name__)
        indices={}
    previous={}
    if previous_root:
        path=previous_root/"portfolio-quality.json"
        if path.is_file():
            previous=json.loads(path.read_text())
            require_paper(previous)
    observation=valuation(book,qmap,fallback,datetime.now(timezone.utc))
    report=dict(research_only=True,trading_enabled=False,source_observed_at=paper["observed_at"],
                model_equity=book["equity"],valuation=observation,
                fallback_attempted=len(fallback),benchmarks=benchmarks(book,paper["observed_at"],indices,previous),
                limitations=["valuation_only_never_execution","model_borrow_and_cash_as_of_paper_snapshot",
                             "portfolio_pnl_has_provisional_costs_and_may_have_stale_marks",
                             "benchmarks_start_at_first_paired_observation_not_inception"])
    (root/"portfolio-quality.json").write_text(json.dumps(report,ensure_ascii=False,allow_nan=False))
    print("QUALITY COVERAGE",observation["count"],observation["total"],"fallback",len(fallback),
          "orderbook_marks",sum(m["source"]=="finam_orderbook" for m in observation["marks"].values()),
          "missing",observation["missing"])
    print("QUALITY BENCHMARKS",[(k,v["status"],v.get("index_at")) for k,v in report["benchmarks"].items()])
    return report


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--previous",type=Path,default=Path("previous-paper"))
    parser.add_argument("--max-fallback",type=int,default=15)
    a=parser.parse_args()
    if not 0<=a.max_fallback<=20: parser.error("max_fallback")
    run(a.root,a.previous,a.max_fallback)
