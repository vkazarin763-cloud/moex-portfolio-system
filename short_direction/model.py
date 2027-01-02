"""Offline SHORT research labels only. No broker, price loader or book."""
from datetime import datetime, timedelta
from math import isfinite

def baseline(m):
    default="WATCH" if m["state"]=="WATCH" else "INSUFFICIENT"
    if not m.get("ticker") or "relative_pe" not in m or m.get("profitability")!="positive":
        return default
    sign=m.get("cash_flow_sign")
    if m["relative_pe"]<1 and (m.get("gics")==40 or sign=="positive"):
        return "LONG_RESEARCH"
    if m["relative_pe"]>1 and sign=="negative":
        return "SHORT_RESEARCH"
    return default

# All changes current minus year-ago, same period and perimeter.
rules={"industrial":(("operating_margin_pp",-2),("cfo_margin_pp",-2),("coverage_change_x",-1)),
       "bank":(("roe_pp",-2),("nim_pp",-0.5),("capital_ratio_pp",-1)),
       "holding":(("nav_per_share_pct",-10),("dividend_cover_change_x",-0.5),("cash_interest_cover_change_x",-1))}

def require(ok):
    if not ok:
        raise ValueError()

def value(x):
    require(type(x) in (float,int) and isfinite(x))
    return x

def stamp(s):
    t=datetime.fromisoformat(s)
    require(t.utcoffset() is not None)
    return t

def financial(f,now):
    require(f["comparable"] is True and stamp(f["period_end"])<=stamp(f["published"])<=stamp(f["known"])<=now)
    require(now-stamp(f["period_end"])<=timedelta(days=180))
    return sum(value(f[k])<=v for k,v in rules[f["route"]])>=2

def market(m,now):
    # Independent official prior 21 close instants supplied by calendar adapter.
    times=list(map(stamp,m["calendar"]))
    require(len(times)==21 and times==sorted(set(times)) and times[-1]<=now<=times[-1]+timedelta(minutes=30))
    require(m["actions_reconciled"] is True and m["basis"]=="RUB_gross_total_return")
    returns=[]
    for name in ("stock","index","sector"):
        bars=m[name]
        require([stamp(b["close"]) for b in bars]==times)
        require(all(t<=stamp(b["known"])<=now and value(b["level"])>0 for t,b in zip(times,bars)))
        returns.append(bars[-1]["level"]/bars[0]["level"]-1)
    stock,index,sector=returns
    return stock<0,stock<=index-.05 and stock<=sector-.05,index<0

def labels(x,cutoff):
    out=dict(financial=None,fall=None,weak=None,bear=None,combined=None,conditional=None,
             paper_fill_allowed=False,execution_allowed=False)
    errors=(KeyError,ValueError,TypeError,OverflowError)
    try:
        now=stamp(cutoff)
        require(x["point_in_time_member"] is True and x["identity_verified"] is True)
    except errors:
        return out
    try:
        out["financial"]=financial(x["filing"],now)
    except errors:
        pass
    try:
        out["fall"],out["weak"],out["bear"]=market(x["panel"],now)
    except errors:
        pass
    if None not in (out["financial"],out["weak"]):
        out["combined"]=out["financial"] and out["weak"]
        out["conditional"]=out["combined"] and out["bear"]
    return out

def scenario(round_trip_bp,apr_pct,days,dividend_pct):
    """Flat notional breakeven percentage, no execution implication."""
    require(all(value(n)>=0 for n in (round_trip_bp,apr_pct,days,dividend_pct)))
    return round_trip_bp/100+apr_pct*days/365+dividend_pct
