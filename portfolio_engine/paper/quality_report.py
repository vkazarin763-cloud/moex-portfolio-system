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


from .benchmark_sync import KINDS, compare

INDEXES = tuple(KINDS)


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


def benchmarks(book, observed_at, indices, previous, *, quotes=None, receipts=None):
    prior = previous.get("benchmarks", {})
    components = {t: (quotes or {}).get(t) for t in book["positions"]}
    return {symbol: compare(symbol, indices.get(symbol), book, components, observed_at,
                            "exit", (receipts or {}).get(symbol), prior.get(symbol))
            for symbol in INDEXES}


def index_snapshot():
    client=MoexISSClient()
    ca=os.getenv("QUALITY_PUBLIC_CA")
    if ca:
        client.http.verify=ca
    data=client._get("engines/stock/markets/index/securities.json", {"iss.only":"marketdata"})
    return {r["SECID"]:dict(price=r.get("CURRENTVALUE"),at=timestamp(r))
            for r in _rows(data,"marketdata") if r.get("SECID") in INDEXES}


def run(root=Path("."), previous_root=None, max_fallback=15, *, receipts=None):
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
                fallback_attempted=len(fallback),benchmarks=benchmarks(book,paper["observed_at"],indices,previous,quotes=qmap,receipts=receipts),
                limitations=["valuation_only_never_execution","model_borrow_and_cash_as_of_paper_snapshot",
                             "portfolio_pnl_has_provisional_costs_and_may_have_stale_marks",
                             "explicit_verified_benchmark_series_required"])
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
