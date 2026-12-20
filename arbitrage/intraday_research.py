"""Forward observations and independent indicative statistical experiments.

No order endpoints. Fixed research parameters, no historical optimization.
Strict source-time and REST/WS consistency samples are never pooled.
"""
import argparse
import asyncio
from collections import Counter,deque
from decimal import Decimal as D
import json
import os
from math import lcm
import time
from urllib.parse import quote

from arbitrage.live_basis import Pair
from arbitrage.perp_dated import spec
from arbitrage.finam_probe import request
from arbitrage.stream_probe import observe

GROUPS={"sber":("SBERF@RTSX","SRH7@RTSX","SRM7@RTSX"),
        "gazp":("GAZPF@RTSX","GZH7@RTSX","GZM7@RTSX")}
HORIZONS=(30,60,120)


def pnl(q,x,narrow,units):
    lb,la,rb,ra=q
    xb,xa,yb,ya=x
    if narrow:
        gross=units*(xb-la+rb-ya)
        fees=units*(xb+rb)*D(".0008")
        reserve=units*(la+rb)*D(".001")
    else:
        gross=units*(lb-xa+yb-ra)
        fees=units*(lb+yb)*D(".0008")
        reserve=units*(lb+ra)*D(".001")
    return gross-fees-reserve


def quotes(row,mode):
    if row["status"]!=mode or row["quantity_verified"] is not False or row["exchange_freshness_verified"] is not False:
        raise ValueError("unexpected evidence")
    t=row["observed_at_ms"]
    stamps=row["source_book_ms"]
    if type(t) is not int or len(stamps)!=2 or any(type(x) is not int or not 0<x<=t for x in stamps):
        raise ValueError("bad source time")
    if mode=="strict_source_filter":
        if t-min(stamps)>2000 or max(stamps)-min(stamps)>1000:
            raise ValueError("not strict")
    elif mode=="consistent_only":
        a,b=row["request_intervals_ms"]
        if any(len(x)!=2 or any(type(v) is not int for v in x) or not 0<x[0]<=x[1]<=t for x in (a,b)) or max(a[0],b[0])>min(a[1],b[1]) or max(a[1],b[1])!=t or t-min(a[0],b[0])>2000:
            raise ValueError("bad interval")
    else:
        raise ValueError("unknown mode")
    q=tuple(D(row[k]) for k in ("left_bid","left_ask","right_bid","right_ask"))
    if not all(x.is_finite() for x in q) or not (0<q[0]<q[1] and 0<q[2]<q[3]):
        raise ValueError("bad quotes")
    return t,q


def experiment(rows,units,mode,horizon):
    hist=deque(maxlen=30)
    last=None
    position=None
    counts=Counter()
    closed=[]
    unresolved=[]
    gap=5000 if mode=="strict_source_filter" else 45000
    for row in rows:
        t,q=quotes(row,mode)
        if last is not None and t<=last:
            raise ValueError("unordered observations")
        if last is not None and t-last<1000:
            counts["subsecond_skipped"]+=1
            continue
        if last is not None and t-last>gap:
            hist.clear()
            if position:
                unresolved.append(dict(opened_ms=position[0],entry_quotes=position[1],
                    direction="narrow" if position[2] else "widen",reason="gap"))
                position=None
        last=t
        counts["samples"]+=1
        lb,la,rb,ra=q
        mid=(rb+ra-lb-la)/2
        if position:
            opened,entry,narrow,target=position
            hit=ra-lb<=target if narrow else rb-la>=target
            if hit or t-opened>=horizon*1000:
                net=pnl(entry,q,narrow,units)
                closed.append(dict(opened_ms=opened,closed_ms=t,net_before_carry=net,
                    direction="narrow" if narrow else "widen",reason="target" if hit else "time_limit"))
                counts["closed"]+=1
                position=None
        elif len(hist)>=10:
            mean=sum(hist)/len(hist)
            std=(sum((x-mean)**2 for x in hist)/(len(hist)-1)).sqrt()
            if std>0 and abs(mid-mean)>=2*std:
                counts["deviations"]+=1
                narrow=mid>mean
                target_mid=(lb+la)/2+mean
                half=(ra-rb)/2
                if target_mid>half and pnl(q,(lb,la,target_mid-half,target_mid+half),narrow,units)>1:
                    position=(t,q,narrow,mean)
                    counts["opened"]+=1
                else:
                    counts["below_cost"]+=1
        else:
            counts["warming_up"]+=1
        hist.append(mid)
    if position:
        unresolved.append(dict(opened_ms=position[0],entry_quotes=position[1],
            direction="narrow" if position[2] else "widen",reason="end_of_session"))
    return dict(mode=mode,horizon_seconds=horizon,counts=dict(counts),closed=closed,unresolved=unresolved,
        wins=sum(x["net_before_carry"]>0 for x in closed),
        net_before_carry=sum((x["net_before_carry"] for x in closed),D(0)),
        carry_included=False,depth_verified=False,trade_enabled=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group",choices=GROUPS)
    parser.add_argument("--seconds",type=int,default=300)
    a=parser.parse_args()
    if not 1<=a.seconds<=300:
        parser.error("seconds out of range")
    token=request("/v1/sessions",secret=os.environ["FINAM_SECRET"])[0]["token"]
    details=request("/v1/sessions/details",token=token)[0]
    ids=details.get("account_ids",details.get("accountIds"))
    if not isinstance(ids,list) or len(ids)!=1 or not isinstance(ids[0],str) or not ids[0]:
        raise ValueError("single account required")
    account=quote(ids[0],safe="")
    symbols=GROUPS[a.group]
    metadata={}
    for i,s in enumerate(symbols):
        data=request("/v1/assets/"+s+"?account_id="+account,token=token)[0]
        metadata[s]=spec(s,data,i==0,time.time_ns()//1000000)
    pairs=[]
    units={}
    for l,r in ((symbols[0],symbols[1]),(symbols[0],symbols[2]),(symbols[1],symbols[2])):
        name=l.split("@")[0]+"/"+r.split("@")[0]
        pairs.append(Pair(name,l,r,metadata[l][1],metadata[r][1]))
        units[name]=lcm(metadata[l][0],metadata[r][0])
    strict_path="intraday-"+a.group+"-strict.jsonl"
    confirmed_path="intraday-"+a.group+"-confirmed.jsonl"
    with open(strict_path,"x",encoding="utf-8") as strict,open(confirmed_path,"x",encoding="utf-8") as confirmed:
        status=asyncio.run(observe(symbols,a.seconds,token,confirmed_file=confirmed,
                                   pair_set=pairs,strict_file=strict))
    results=[]
    for path,mode in ((strict_path,"strict_source_filter"),(confirmed_path,"consistent_only")):
        with open(path,encoding="utf-8") as f:
            rows=[json.loads(line) for line in f]
        for pair in pairs:
            subset=[r for r in rows if r["pair"]==pair.name]
            for horizon in HORIZONS:
                report=experiment(subset,units[pair.name],mode,horizon)
                report.update(pair=pair.name,hedge_units=units[pair.name],stream_status=status)
                results.append(report)
                print(json.dumps({"intraday_result":{k:v for k,v in report.items() if k not in ("closed","unresolved")},
                                  "unresolved":len(report["unresolved"])},default=str))
    with open("intraday-"+a.group+"-report.json","x",encoding="utf-8") as f:
        json.dump(results,f,default=str,indent=2)
    return status


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"error":type(exc).__name__}))
        raise SystemExit(1)
