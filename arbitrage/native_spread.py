"""Read-only comparison of native and synthetic calendar spreads.

MOEX native spread = far minus near; signed quotes are legal.
Synthetic matching can expose the same liquidity in multiple books.
A positive difference is NOT an independent executable arbitrage.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from datetime import datetime,timezone
import json
import os
import re
import time
from urllib.parse import quote

from arbitrage.carry_scan import catalog, NAME, PRIORITY, integral, decimal_field
from arbitrage.finam_probe import request, SYMBOL
from arbitrage.finam_wire import normalize_book, field
from arbitrage.market_data import decimal_value, timestamp_ms


def triples(assets,year,month,limit=12):
    equity={a["symbol"].split("@")[0] for a in assets
            if a.get("mic")=="MISX" and a.get("type")=="EQUITIES"
            and isinstance(a.get("symbol"),str) and a["symbol"].endswith("@MISX")}
    futures={}
    spreads={}
    for a in assets:
        s=a.get("symbol")
        if a.get("mic")!="RTSX" or not isinstance(s,str) or not SYMBOL.fullmatch(s) or not s.endswith("@RTSX"):
            continue
        if a.get("type")=="SPREADS":
            spreads[s]=a
        if a.get("type")=="FUTURES":
            m=NAME.fullmatch(str(a.get("name","")))
            if m and m[1] in equity and (2000+int(m[3]),int(m[2]))>=(year,month):
                futures.setdefault(m[1],[]).append((2000+int(m[3]),int(m[2]),s))
    out=[]
    for base,items in futures.items():
        items=sorted(items)
        for a,b in zip(items,items[1:]):
            if a[:2]>=b[:2]:
                continue
            near,far=a[2],b[2]
            s=near.split("@")[0]+far.split("@")[0]+"@RTSX"
            expected=f"{base}-{a[1]}.{a[0]%100:02d}-{b[1]}.{b[0]%100:02d}"
            if s in spreads and spreads[s].get("name")==expected:
                out.append((base,near,far,s))
    out.sort(key=lambda t:(PRIORITY.index(t[0]) if t[0] in PRIORITY else len(PRIORITY),t[0],t[1],t[2]))
    # One nearest pair per underlying, avoiding concentrated request budget.
    unique={}
    for t in out:
        unique.setdefault(t[0],t)
    return list(unique.values())[:limit],len(out),len(spreads)


def signed_book(symbol,payload,*,signed=False):
    if payload.get("symbol")!=symbol:
        raise ValueError("symbol mismatch")
    book=field(payload,"orderbook","orderBook")
    if book.get("symbol",symbol)!=symbol:
        raise ValueError("nested symbol mismatch")
    raw=normalize_book(dict(symbol=symbol,is_data_snapshot=True,rows=book["rows"]))
    bids,asks={},{}
    seen=set()
    for r in raw["rows"]:
        sides=[s for s in ("buy_size","sell_size") if s in r]
        if len(sides)!=1 or r.get("action","ACTION_UNSPECIFIED") not in ("ACTION_UNSPECIFIED","ACTION_ADD","ACTION_UPDATE"):
            raise ValueError("invalid snapshot")
        side=sides[0]
        p,q=decimal_value(r["price"]),decimal_value(r[side])
        stamp=timestamp_ms(r["timestamp"])
        key=(side,p,r.get("mpid",""))
        if key in seen or q<=0 or (not signed and p<=0):
            raise ValueError("invalid level")
        seen.add(key)
        target=bids if side=="buy_size" else asks
        target.setdefault(p,[]).append((q,stamp))
    if not bids or not asks or max(bids)>=min(asks):
        raise ValueError("no valid two-sided book")
    b,a=max(bids),min(asks)
    return b,a,min(t for _,t in bids[b]+asks[a])


def compatible(near,far,n,f,now):
    sizes=[]
    expiries=[]
    for sym,s in ((near,n),(far,f)):
        if (s.get("ticker")!=sym.split("@")[0] or s.get("mic")!="RTSX"
                or s.get("type")!="FUTURES" or s.get("quote_currency")!="RUB"
                or abs(decimal_field(s["price_cost"])-1)>D("0.00000001")):
            raise ValueError("unsupported contract")
        details=s["future_details"]
        size=integral(details["contract_size"])
        if integral(s["lot_size"])!=size:
            raise ValueError("ambiguous lot size")
        sizes.append(size)
        expiries.append(timestamp_ms(details["expiration_date"]))
    if sizes[0]!=sizes[1] or not now<expiries[0]<expiries[1]:
        raise ValueError("incompatible legs")


def compare(n,f,s):
    nb,na=n[:2]
    fb,fa=f[:2]
    sb,sa=s[:2]
    if not (0<nb<na and 0<fb<fa and sb<sa):
        raise ValueError("bad quotes")
    synthetic_bid=fb-na
    synthetic_ask=fa-nb
    buy_native=synthetic_bid-sa
    sell_native=sb-synthetic_ask
    return dict(native_bid=sb,native_ask=sa,synthetic_bid=synthetic_bid,
                synthetic_ask=synthetic_ask,buy_native_gross_points=buy_native,
                sell_native_gross_points=sell_native,
                positive_raw_gap=max(buy_native,sell_native)>0,
                indicative_only=True,shared_liquidity_possible=True,
                fees_verified=False,quantity_verified=False,trade_enabled=False)


def main():
    token=request("/v1/sessions",secret=os.environ["FINAM_SECRET"])[0]["token"]
    details=request("/v1/sessions/details",token=token)[0]
    ids=details.get("account_ids",details.get("accountIds"))
    if not isinstance(ids,list) or len(ids)!=1 or not isinstance(ids[0],str) or not ids[0]:
        raise ValueError("single account required")
    account=quote(ids[0],safe="")
    assets=catalog(token)
    date=datetime.now(timezone.utc)
    selected,total,spread_count=triples(assets,date.year,date.month)
    print(json.dumps({"spread_catalog":spread_count,"matched_triples":total,"selected":selected}))
    if not selected:
        # Only public instrument metadata, never account information.
        print(json.dumps({"spread_sample":[{k:a.get(k) for k in ("symbol","name")}
            for a in assets if a.get("mic")=="RTSX" and a.get("type")=="SPREADS"][:20]}))
    counts=Counter()
    rows=[]
    def spec(s):
        return request("/v1/assets/"+s+"?account_id="+account,token=token)[0]
    def book(s,signed):
        start=time.time_ns()//1000000
        data,_=request("/v1/instruments/"+s+"/orderbook",token=token)
        end=time.time_ns()//1000000
        return signed_book(s,data,signed=signed),start,end
    with ThreadPoolExecutor(max_workers=3) as pool:
        for base,n,f,s in selected:
            try:
                ns,fs=[x.result() for x in (pool.submit(spec,n),pool.submit(spec,f))]
                compatible(n,f,ns,fs,time.time_ns()//1000000)
                data=[x.result() for x in (pool.submit(book,n,False),pool.submit(book,f,False),pool.submit(book,s,True))]
                end=max(x[2] for x in data)
                start=min(x[1] for x in data)
                if end-start>2000 or max(x[1] for x in data)>min(x[2] for x in data):
                    counts["slow_or_nonoverlap"]+=1
                    continue
                stamps=[x[0][2] for x in data]
                if max(stamps)>end:
                    counts["future_timestamp"]+=1
                    continue
                r=compare(*(x[0] for x in data))
                r.update(base=base,near=n,far=f,spread=s,request_span_ms=end-start,
                         oldest_top_age_ms=end-min(stamps),top_skew_ms=max(stamps)-min(stamps),
                         strict_freshness=(end-min(stamps)<=2000 and max(stamps)-min(stamps)<=1000),
                         spread_multiplier_verified=False)
                counts["compared"]+=1
                counts["positive_raw_gap"]+=int(r["positive_raw_gap"])
                counts["strict_freshness"]+=int(r["strict_freshness"])
                rows.append(r)
                print(json.dumps({"native_spread_comparison":r},default=str))
            except Exception as exc:
                counts["rejected"]+=1
                print(json.dumps({"spread_rejected":s,"error":type(exc).__name__,"http_status":getattr(exc,"code",None)}))
            time.sleep(.3)
    print(json.dumps({"spread_summary":dict(counts),"selected":len(selected)}))
    with open("spread-research.json","x",encoding="utf-8") as file:
        json.dump({"counts":dict(counts),"rows":rows},file,default=str,indent=2)
    return int(not rows)


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"error":type(exc).__name__,"http_status":getattr(exc,"code",None)}))
        raise SystemExit(1)
