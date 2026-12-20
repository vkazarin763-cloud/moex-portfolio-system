"""Replay live REST/WS consistency observations, never exchange-verified fills.

No broker requests. Prices are already normalized per underlying share.
Brokerage assumptions and reserve are provisional; carry is NOT included.
Every result is explicitly indicative. A replay is not live execution.
"""
import argparse
from collections import deque, Counter
from decimal import Decimal as D
import json
from math import lcm
from arbitrage.live_basis import PAIRS
from arbitrage.live_paper import UNITS

PAIRS_BY_NAME = {p.name:p for p in PAIRS}


def parse(row):
    if (row["status"] != "consistent_only" or row["quantity_verified"] is not False
            or row["exchange_freshness_verified"] is not False):
        raise ValueError("unexpected evidence")
    pair = PAIRS_BY_NAME[row["pair"]]
    now = row["observed_at_ms"]
    if type(now) is not int or now <= 0:
        raise ValueError("invalid observation time")
    times = row["source_book_ms"]
    intervals = row["request_intervals_ms"]
    if (len(times)!=2 or len(intervals)!=2 or any(type(t) is not int or not 0<t<=now for t in times)
            or any(len(x)!=2 or any(type(t) is not int for t in x) or not 0<x[0]<=x[1]<=now for x in intervals)
            or max(x[0] for x in intervals)>min(x[1] for x in intervals)
            or max(x[1] for x in intervals)!=now
            or now-min(x[0] for x in intervals)>2000):
        raise ValueError("invalid consistency interval")
    lb,la,rb,ra = (D(row[k]) for k in ("left_bid","left_ask","right_bid","right_ask"))
    if not all(x.is_finite() for x in (lb,la,rb,ra)) or not (0<lb<la and 0<rb<ra):
        raise ValueError("invalid prices")
    return pair,now,(lb,la,rb,ra)


def rates(pair):
    return tuple(D(".0028") if s.endswith("@MISX") else D(".0008")
                 for s in (pair.left,pair.right))


def economics(pair, entry, exit_, narrow):
    """One matched bundle, observed or explicitly hypothetical exit sides."""
    lb,la,rb,ra = entry
    xb,xa,yb,ya = exit_
    h=lcm(UNITS[pair.left],UNITS[pair.right])
    lrate,rrate=rates(pair)
    if narrow:
        gross=h*((xb-la)+(rb-ya))
        fees=h*(xb*lrate+rb*rrate)
        reserve=h*(la+rb)*D(".001")
    else:
        gross=h*((lb-xa)+(yb-ra))
        fees=h*(lb*lrate+yb*rrate)
        reserve=h*(lb+ra)*D(".001")
    return dict(gross=gross,broker_fee=fees,reserve=reserve,
                net_before_carry=gross-fees-reserve,hedge_units=h)


def target_quotes(entry,target):
    # Hold the left midpoint fixed, preserve both observed bid/ask widths.
    lb,la,rb,ra=entry
    mid=(lb+la)/2+target
    half=(ra-rb)/2
    if mid-half<=0:
        raise ValueError("nonpositive hypothetical exit")
    return lb,la,mid-half,mid+half


def replay(rows):
    states={}
    for row in rows:
        pair,now,q=parse(row)
        s=states.setdefault(pair.name,dict(history=deque(maxlen=12),last=None,
            counts=Counter(),position=None,closed=[],scenario_best=None))
        if s["last"] is not None and now<=s["last"]:
            raise ValueError("duplicate or unordered pair observation")
        if s["last"] is not None and now-s["last"]>90000:
            s["history"].clear()
            if s["position"] is not None:
                s["counts"]["unresolved_gap"]+=1
                s["position"]=None
        s["last"]=now
        s["counts"]["observations"]+=1
        lb,la,rb,ra=q
        mid=(rb+ra-lb-la)/2
        hist=s["history"]
        family=("perpetual" if pair.right.endswith("F@RTSX") else
                "dated" if pair.left.endswith("@MISX") else "calendar")
        target=D(0) if family=="dated" else sum(hist)/len(hist) if len(hist)>=5 else None
        if target is not None:
            for narrow in (True,False):
                try:
                    e=economics(pair,q,target_quotes(q,target),narrow)
                except ValueError:
                    continue
                s["counts"]["scenarios"]+=1
                if s["scenario_best"] is None or e["net_before_carry"]>s["scenario_best"]["net_before_carry"]:
                    s["scenario_best"]=dict(**e,direction="narrow" if narrow else "widen",
                        target_basis=target,observed_at_ms=now)
        # Separate statistical replay: fixed prior mean, no look-ahead.
        if s["position"] is not None:
            opened,entry,narrow,mean=s["position"]
            hit=(ra-lb<=mean) if narrow else (rb-la>=mean)
            if hit or now-opened>=60000:
                e=economics(pair,entry,q,narrow)
                s["closed"].append(dict(**e,opened_ms=opened,closed_ms=now,
                    reason="target" if hit else "time_limit",direction="narrow" if narrow else "widen"))
                s["counts"]["closed"]+=1
                s["position"]=None
        elif len(hist)>=5:
            mean=sum(hist)/len(hist)
            std=(sum((x-mean)**2 for x in hist)/(len(hist)-1)).sqrt()
            if std>0 and abs(mid-mean)>=2*std:
                narrow=mid>mean
                try:
                    e=economics(pair,q,target_quotes(q,mean),narrow)
                except ValueError:
                    e=None
                if e is not None and e["net_before_carry"]>1:
                    s["position"]=(now,q,narrow,mean)
                    s["counts"]["opened"]+=1
                else:
                    s["counts"]["below_cost_threshold"]+=1
        hist.append(mid)
    out=[]
    for name,s in states.items():
        pair=PAIRS_BY_NAME[name]
        family=("perpetual" if pair.right.endswith("F@RTSX") else
                "dated" if pair.left.endswith("@MISX") else "calendar")
        out.append(dict(pair=name,scenario_strategy=family,mode="indicative_replay",
            carry_included=False,depth_verified=False,tariff_verified=False,
            counts=dict(s["counts"]),best_scenario=s["scenario_best"],
            statistical_closed=s["closed"],open_at_end=s["position"] is not None,
            statistical_net_before_carry=sum((x["net_before_carry"] for x in s["closed"]),D(0))))
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("files",nargs="+")
    p.add_argument("--output",required=True)
    a=p.parse_args()
    rows=[]
    for path in a.files:
        with open(path,encoding="utf-8") as f:
            rows.extend(json.loads(line) for line in f if line.strip())
    result=replay(sorted(rows,key=lambda x:x["observed_at_ms"]))
    with open(a.output,"x",encoding="utf-8") as f:
        json.dump(result,f,default=str,indent=2)
    for row in result:
        print(json.dumps({"confirmed_replay":row},default=str))


if __name__=="__main__":
    main()
