"""Calendar-year cumulative flows. Separate document availability from publication."""
from datetime import date, datetime, timedelta
from calendar import monthrange
import re
from ..fundamentals.cashflow_quality import number

FLOW_FIELDS={"cfo","capex","revenue","profit","lease_principal","ppe","intangibles"}
BASIS=("issuer_key","scope","currency","scale","method","standard")


def available(source,now,mode):
    if mode not in ("paper","historical") or not now.tzinfo:
        raise ValueError("invalid clock")
    if not re.fullmatch("[a-f0-9]{64}",source["sha256"]) or not source["url"].startswith("https://"):
        raise ValueError("document identity")
    seen=datetime.fromisoformat(source["retrieved_at"])
    if not seen.tzinfo or seen>now:
        raise ValueError("future or naive observation")
    if source.get("published_at"):
        pub=datetime.fromisoformat(source["published_at"])
        if not pub.tzinfo or pub>seen:
            raise ValueError("publication chronology")
    elif mode=="historical":
        raise ValueError("historical publication unknown")
    if mode=="historical" and source.get("version_verified") is not True:
        raise ValueError("revision unverified")
    return seen


def rolling(annual,current,prior,now,mode="paper"):
    rows=(annual,current,prior)
    if any(not annual.get(k) and annual.get(k)!=0 for k in BASIS) or any(
            r[k]!=annual[k] for k in BASIS for r in rows):
        raise ValueError("incompatible basis")
    if annual["standard"]!="IFRS" or annual["scale"] not in (0,3,6,9):
        raise ValueError("unsupported standard or scale")
    end=date.fromisoformat(current["end"])
    y,m=end.year,end.month
    if m not in (3,6,9) or end.day!=monthrange(y,m)[1]:
        raise ValueError("calendar YTD only")
    dates=(date(y-1,12,31),end,end.replace(year=y-1))
    seen=[]
    for r,d in zip(rows,dates):
        when=available(r["source"],now,mode)
        if r["start"]!=f"{d.year}-01-01" or r["end"]!=d.isoformat() or when.date()<d:
            raise ValueError("period mismatch")
        if mode=="historical" and datetime.fromisoformat(r["source"]["published_at"]).date()<d:
            raise ValueError("premature publication")
        seen.append(when)
    fields=set(current["values"])
    if not fields or fields-FLOW_FIELDS or any(set(r["values"])!=fields for r in rows):
        raise ValueError("missing or non-additive metric")
    values={}
    for k in sorted(fields):
        a,b,c=[number(r["values"][k]) for r in rows]
        if None in (a,b,c) or (k in {"capex","ppe","intangibles","lease_principal"} and min(a,b,c,a+b-c)<0):
            raise ValueError("missing value or ambiguous outflow")
        values[k]=str(a+b-c)
    if "capex" not in values and {"ppe","intangibles"}<=fields:
        values["capex"]=str(number(values["ppe"])+number(values["intangibles"]))
    if "capex" in values and "cfo" in values:
        values["fcf"]=str(number(values["cfo"])-number(values["capex"]))
    return dict({k:annual[k] for k in BASIS},period_start=(dates[2]+timedelta(days=1)).isoformat(),
                period_end=end.isoformat(),available_by=max(seen).isoformat(),values=values,
                inputs=rows,approved=False,eligible=False,formula="FY + current YTD - prior YTD")


def attach(verified,packet,now,mode="paper"):
    """Only enrich a separately approved industrial strategy row, never create approval."""
    if any(verified.get(k) is not True for k in ("approved","perimeter_verified","cashflow_verified")):
        raise ValueError("independent approval missing")
    fresh=rolling(*packet["inputs"],now,mode)
    if fresh["values"]!=packet["values"] or fresh["currency"]!="RUB":
        raise ValueError("revision or currency")
    if any(verified[k]!=fresh[k] for k in ("issuer_key","period_start","period_end","scope","method")):
        raise ValueError("review identity")
    if verified["source_hashes"]!=[r["source"]["sha256"] for r in fresh["inputs"]]:
        raise ValueError("review revision")
    if verified["accounting_basis"]!="IFRS_GROUP_TTM" or verified["unit"]!="RUB":
        raise ValueError("engine basis")
    row=dict(verified)
    for k in ("cfo","capex","fcf"):
        value=number(fresh["values"][k]).scaleb(fresh["scale"])
        if number(row["primary"].get(k))!=value or (k in row and number(row[k])!=value):
            raise ValueError("independent reconciliation")
        row[k]=format(value,"f")
    row["cashflow_available_by"]=fresh["available_by"]
    return row
