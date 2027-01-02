"""Trusted boundary for research-only evidence. Rules live in frozen model.py."""
from datetime import date, timedelta
from hashlib import sha256
import json,re
from model import stamp, require, labels, rules, value, scenario

ERRORS=(KeyError,TypeError,ValueError,OverflowError,AttributeError,ZeroDivisionError)
def source(s,now):
    require(re.fullmatch('[0-9a-f]{64}',s['sha256']) and s['url'].startswith('https://'))
    require(stamp(s['published'])<=stamp(s['known'])<=now)

def pair(f,route,now):
    source(f,now)
    require(f["scope"]=="IFRS_group" and f["revision_status"]=="original_reviewed")
    require(f["currency"]=="RUB" and f["scale"] in ("RUB","thousand","million"))
    require(f["same_perimeter"] is True and f["route"]==route)
    old,new=f["periods"]
    a,b,c,d=[date.fromisoformat(x[k]) for x in (old,new) for k in ("start","end")]
    require(a<=b<c<=d and a.replace(year=c.year)==c and c.year==a.year+1
            and b.replace(year=d.year)==d and d.year==b.year+1)
    require(stamp(f["period_end"]).date()==d and stamp(f["period_end"])<=stamp(f["published"]))
    out=dict(route=route,comparable=True,period_end=f["period_end"],published=f["published"],known=f["known"])
    for k,_ in rules[route]:
        unit="percent" if k.endswith("_pp") else "RUB_per_share" if k.endswith("_pct") else "times"
        def line(p):
            item=p["metrics"][k]
            require(item["unit"]==unit and type(item["page"]) is int and item["page"]>0)
            return value(item["level"])
        prior,current=line(old),line(new)
        if unit=="RUB_per_share":
            require(prior>0)
            out[k]=100*(current/prior-1)
        else:
            out[k]=current-prior
    return out

def panel(p,identity,now):
    require(p["membership"]["binding"]==[identity[k] for k in ("isin","sector_tr")])
    require(p["actions"]["isin"]==identity["isin"])
    require(p["basis"]=="RUB_gross_total_return" and p["actions_reconciled"] is True)
    for key in ("membership","actions","sessions"):
        source(p[key],now)
    require(p["membership"]["whole_window"] is True and p["sessions"]["board"]=="TQBR")
    require(p["sessions"]["closes"]==p["calendar"] and len(set(stamp(t).date() for t in p["calendar"]))==21)
    require(p["sessions"]["latest_closed"]==p["calendar"][-1])
    require(identity["sector_tr"] not in ("IMOEX","MCFTR",identity["isin"],""))
    for k,code in (("stock",identity["isin"]),("index","MCFTR"),("sector",identity["sector_tr"])):
        s=p["sources"][k]
        source(s,now)
        require(s["series"]==code and s["basis"]==p["basis"])
        require(all(stamp(b["known"])<=stamp(s["known"]) for b in p[k]))
    return p

def classify(r,e,cut):
    now=stamp(cut)
    x={}
    reasons=[]
    try:
        i=e["identity"]
        source(i,now)
        require(i["issuer_key"]==r["issuer_key"] and i["ticker"]==r["ticker"] and i["board"]=="TQBR")
        require(i["isin"]==r["isin"] and re.fullmatch("[A-Z]{2}[A-Z0-9]{9}[0-9]",i["isin"]))
        require(i["share_class"] in ("ordinary","preferred") and i["route"] in rules)
        require(i["gics"]==r["gics"] and type(i["gics"]) is int and i["member"] is True)
        require((i["route"]!="bank" or i["gics"]==40) and (i["route"]!="industrial" or i["gics"]!=40))
        require(stamp(i["valid_from"])<=now<stamp(i["valid_until"]))
        require(i["sector_tr"] and i["sector"]==r["sector"] and i["sector"])
        x.update(identity_verified=True,point_in_time_member=True)
    except ERRORS:
        reasons.append("identity_or_membership_unverified")
    if x:
        try:
            require(e["filing"]["binding"]==[i[k] for k in ("issuer_key","isin","share_class")])
            x["filing"]=pair(e["filing"],i["route"],now)
        except ERRORS:
            reasons.append("filing_basis_or_revision")
        try:
            x["panel"]=panel(e["panel"],i,now)
        except ERRORS:
            reasons.append("series_calendar_or_actions")
    result=labels(x,cut)
    if result["financial"] is None:
        reasons.append("missing_valid_comparison")
    if result["weak"] is None:
        reasons.append("missing_synchronous_20")
    def status(v):
        return "UNKNOWN" if v is None else "SHORT_RESEARCH" if v else "WATCH"
    result["alternatives"]={k:status(result[k]) for k in ("financial","weak","combined","conditional")}
    result.update(status=status(result["combined"]),reasons=reasons,gate_pass=False,
                  borrow="UNKNOWN",performance="BLOCKED")
    return result

def decode(raw,external_pin,cut):
    # Caller independently authenticates the exact reviewed package incl mappings.
    require(sha256(raw).hexdigest()==external_pin)
    def unique(items):
        require(len(items)==len(dict(items)))
        return dict(items)
    d=json.loads(raw,object_pairs_hook=unique)
    require(d["schema"]=="short-pit/1" and d["cutoff"]==cut)
    by={r["identity"]["issuer_key"]:r for r in d["rows"]}
    require(len(by)==len(d["rows"]))
    return by

def stress(capital,notional,rise_pct,round_trip_bp,apr_pct,days,dividend_pct):
    require(value(capital)>0 and 0<value(notional)<=capital and value(rise_pct)>=-100)
    cost=scenario(round_trip_bp,apr_pct,days,dividend_pct)
    pnl=-notional*(rise_pct+cost)/100
    return dict(pnl=pnl,capital_after=capital+pnl,deficit=max(0,-capital-pnl),
                borrow="UNKNOWN",recall="UNKNOWN",margin="UNKNOWN",paper_fill_allowed=False)
