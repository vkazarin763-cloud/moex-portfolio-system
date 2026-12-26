"""Pre-registered OFZ total-return companion for the secondary NVTK paper mark."""
import argparse
import hashlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from ..fundamentals.forecast_registry import atomic_new, digest, parse_clock, strict_json
from . import finam_forward_observation as secondary

PIN="2b7b228b7236f783a7bfca6bd66f314de63cf4eabe186903c01689a996c338e4"
REG=Path(__file__).resolve().parents[2]/"research/forward/nvtk-ofz-companion.json"

def registration():
    raw=REG.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PIN:raise ValueError("registration changed")
    x=strict_json(raw)
    if x["secondary_registration"]!=secondary.PIN or x["trade_enabled"] is not False:
        raise ValueError("inconsistent experiment")
    return x

def _build(payload,snapshot,now):
    r=registration()
    day=snapshot["day"]; observed=parse_clock(snapshot["observed_at"])
    marks=secondary.validate(snapshot,day,now)
    if not observed>parse_clock(r["registered_at"]):
        raise ValueError("quote before preregistration")
    if payload.get("meta",{}).get("is_delayed") is not False:
        raise ValueError("delayed or missing timestamp")
    symbols={secondary.registration()["stock_symbol"],secondary.registration()["index_symbol"],r["symbol"]}
    items=payload["items"]
    if len(items)!=3 or {x.get("symbol") for x in items}!=symbols:
        raise ValueError("exact stock, MCFTR and RGBITR batch required")
    base={"items":[x for x in items if x["symbol"]!=r["symbol"]],"meta":{"is_delayed":False}}
    if secondary.capture(base,day,observed)!=snapshot:
        raise ValueError("secondary record is not from this batch")
    q,=[x for x in items if x["symbol"]==r["symbol"]]
    if q.get("status"):raise ValueError("unavailable index")
    stamp=parse_clock(q["as_of"])
    if (stamp.astimezone(secondary.MSK).date()!=observed.astimezone(secondary.MSK).date()
        or not timedelta(0)<=observed-stamp<=timedelta(seconds=r["max_age_seconds"])
        or any(abs(stamp-parse_clock(row["as_of"]))>timedelta(seconds=r["max_skew_seconds"]) for row in marks.values())):
        raise ValueError("stale or unmatched benchmark")
    level=secondary.num(q["last"])
    if level<=0:raise ValueError("invalid index")
    mark={"symbol":r["symbol"],"as_of":q["as_of"],"last":str(level)}
    return {"registration_sha256":PIN,"secondary_snapshot_sha256":digest(snapshot),"day":day,"observed_at":snapshot["observed_at"],
            "benchmark":mark,"benchmark_sha256":digest(mark),"source":r["quote_source"],"trade_enabled":False}

def capture(payload,snapshot,now):
    seen=parse_clock(snapshot['observed_at'])
    secondary.within(snapshot['day'],now,secondary.registration())
    if not timedelta(0)<=now-seen<=timedelta(seconds=60):raise ValueError('companion capture must be contemporaneous')
    return _build(payload,snapshot,now)

def validate(comp,snapshot,now):
    if comp.get("registration_sha256")!=PIN or comp.get("secondary_snapshot_sha256")!=digest(snapshot):
        raise ValueError("unmatched companion")
    if digest(comp["benchmark"])!=comp["benchmark_sha256"]:
        raise ValueError("benchmark changed")
    m=snapshot["marks"]
    raw={"items":[m["stock"],m["index"],comp["benchmark"]],"meta":{"is_delayed":False}}
    if _build(raw,snapshot,now)!=comp:
        raise ValueError("companion changed")
    return secondary.num(comp["benchmark"]["last"])

def compare(entry,exit,first,second,now,secondary_result=None):
    r=registration()
    if (entry["day"],exit["day"])!=(secondary.registration()["entry_date"],secondary.registration()["exit_date"]):
        raise ValueError("wrong dates")
    start=validate(first,entry,now);end=validate(second,exit,now)
    w=D(r["weight_nav_bp"])
    ofz=w*(end/start-1)
    result={"registration_sha256":PIN,"unit":"NAV bp","ofz_gross_benchmark_bp":str(ofz),"benchmark_costs_included":False,
            "ofz_is_risk_free":False,"source":r["index_source"],"secondary_relative_ofz_bp":None,"trade_enabled":False}
    if secondary_result is not None:
        if (secondary_result.get("registration_sha256")!=secondary.PIN or
            secondary_result.get("source_records")!=[digest(entry),digest(exit)]
            or secondary_result.get("unit")!="NAV bp" or secondary_result.get("trade_enabled") is not False):
            raise ValueError("wrong secondary comparison")
        result["secondary_relative_ofz_bp"]=str(secondary.num(secondary_result["net_model_bp"])-ofz)
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__); cmds=parser.add_subparsers(dest="action",required=True)
    c=cmds.add_parser("capture")
    for x in ("quotes","secondary","output"):c.add_argument("--"+x,type=Path,required=True)
    c=cmds.add_parser("compare")
    for x in ("entry","exit","first","second","output"):c.add_argument("--"+x,type=Path,required=True)
    c.add_argument("--secondary-comparison",type=Path)
    a=parser.parse_args();now=datetime.now(timezone.utc)
    def read(p):return strict_json(p.read_bytes())
    if a.action=="capture":out=capture(read(a.quotes),read(a.secondary),now)
    else:out=compare(read(a.entry),read(a.exit),read(a.first),read(a.second),now,read(a.secondary_comparison) if a.secondary_comparison else None)
    atomic_new(a.output,out)
    print("OFZ reference",a.action,"sha256",hashlib.sha256(a.output.read_bytes()).hexdigest())

if __name__=="__main__":main()
