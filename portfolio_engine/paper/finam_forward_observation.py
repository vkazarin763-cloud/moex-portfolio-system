"""Secondary read-only marks for one pre-registered NVTK observation.

Never submits orders, cannot retroactively replace the primary MOEX series.
Only the supplied public quote snapshot is inspected.
"""
import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from urllib.parse import urlparse
from ..fundamentals.forecast_registry import atomic_new, digest, parse_clock, strict_json
from .forward_event import registration as primary_registration

PIN="2d1d9963387e0e5331b08cbb22ae136dfec12e19083fdb298e7d07d3bed91d04"
REG=Path(__file__).resolve().parents[2]/"research/forward/nvtk-finam-secondary.json"
MSK=timezone(timedelta(hours=3))


def registration():
    raw=REG.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PIN:raise ValueError("registration changed")
    r=strict_json(raw)
    p=primary_registration()
    if (r["underlying_registration_sha256"]!=p["registration_sha256"]
        or (r["entry_date"],r["exit_date"])!=(p["entry_date"],p["exit_date"])
        or r["secondary_method"] is not True or r["count_as_independent_hypothesis"] is not False
        or r["trade_enabled"] is not False):
        raise ValueError("primary registration mismatch")
    return r


def num(x):
    if isinstance(x,bool):raise ValueError("boolean price")
    try:v=D(str(x))
    except Exception as e:raise ValueError("invalid number") from e
    if not v.is_finite():raise ValueError("nonfinite")
    return v


def within(day, observed,r):
    local=observed.astimezone(MSK)
    start=datetime.fromisoformat(day+"T"+r["window_msk"][0]+":00+03:00")
    end=datetime.fromisoformat(day+"T"+r["window_msk"][1]+":00+03:00")
    if day not in (r["entry_date"],r["exit_date"]) or not start<=local<=end or observed<=parse_clock(r["registered_at"]):
        raise ValueError("outside pre-registered window")
    return True


def capture(payload,day,observed):
    r=registration()
    within(day,observed,r)
    if payload.get("meta",{}).get("is_delayed") is not False:
        raise ValueError("delay unknown or delayed")
    rows=payload.get("items")
    if not isinstance(rows,list) or len(rows)!=2:
        raise ValueError("must provide one stock and one index")
    expected={r["stock_symbol"],r["index_symbol"]}
    if {x.get("symbol") for x in rows}!=expected or any(x.get("status") for x in rows):
        raise ValueError("missing or unavailable symbol")
    pairs={x["symbol"]:x for x in rows}
    s,i=pairs[r["stock_symbol"]],pairs[r["index_symbol"]]
    clocks=[parse_clock(v["as_of"]) for v in (s,i)]
    if (any(t.astimezone(MSK).date()!=observed.astimezone(MSK).date() or not timedelta(0)<=observed-t<=timedelta(seconds=r["quote_max_age_seconds"]) for t in clocks)
        or abs(clocks[0]-clocks[1])>timedelta(seconds=r["pair_max_skew_seconds"])):
        raise ValueError("stale, asynchronous or future quote")
    bid,ask,last,idx=map(num,(s["bid"],s["ask"],s["last"],i["last"]))
    if not 0<bid<=ask or last<=0 or idx<=0 or (ask-bid)/((ask+bid)/2)>D(r["spread_max_fraction"]):
        raise ValueError("invalid price or wide spread")
    # Canonicalize only public quote fields; do not persist account or connector metadata.
    marks={"stock":{"symbol":s["symbol"],"as_of":s["as_of"],"bid":str(bid),"ask":str(ask),"last":str(last)},
           "index":{"symbol":i["symbol"],"as_of":i["as_of"],"last":str(idx)}}
    return {"registration_sha256":PIN,"day":day,"observed_at":observed.astimezone(timezone.utc).isoformat(),
           "source":r["data_source"],"is_delayed":False,"marks":marks,"marks_sha256":digest(marks),
           "mode":"secondary_quote_reference_not_execution","trade_enabled":False}


def validate(record,day,now):
    if record.get("registration_sha256")!=PIN:raise ValueError("wrong record")
    seen=parse_clock(record["observed_at"])
    if seen>now:raise ValueError("future observation")
    marks=record["marks"]
    if digest(marks)!=record["marks_sha256"]:raise ValueError("modified mark")
    reconstructed=capture({"items":[marks["stock"],marks["index"]],"meta":{"is_delayed":record["is_delayed"]}},day,seen)
    if reconstructed!=record:raise ValueError("changed record")
    return marks


def compare(start,end,review,document,now):
    r=registration()
    a=validate(start,r["entry_date"],now)
    b=validate(end,r["exit_date"],now)
    uri=urlparse(review["source_url"])
    if (uri.scheme!="https" or uri.hostname not in ("www.novatek.ru","www.moex.com","iss.moex.com")
        or review.get("registration_sha256")!=PIN or review.get("stock_symbol")!=r["stock_symbol"]
        or review.get("interval")!=[r["entry_date"],r["exit_date"]] or review.get("currency")!="RUB"
        or review.get("no_splits") is not True or review.get("complete") is not True
        or hashlib.sha256(document).hexdigest()!=review.get("raw_sha256")
        or not parse_clock(end["observed_at"])<=parse_clock(review["observed_at"])<=now):
        raise ValueError("unverified distributions/adjustments")
    div=num(review["gross_dividend_per_share"])
    if div<0:raise ValueError("invalid dividend")
    ask=num(a["stock"]["ask"]);bid=num(b["stock"]["bid"]);i0=num(a["index"]["last"]);i1=num(b["index"]["last"])
    w=D(r["weight_nav_bp"])
    pnl=w*((bid+div)/ask-1)
    fee=w*(1+bid/ask)*D(r["commission_bp_each_way"])/10000
    stress_fee=w*(bid/ask)*D(r["stress_sell_commission_bp"])/10000
    index=w*(i1/i0-1)
    return {"registration_sha256":PIN,"mode":"secondary_price_reference_not_execution","unit":"NAV bp",
            "price_and_dividend_minus_quote_spread_bp":str(pnl),
            "commission_model_bp":str(fee),"net_model_bp":str(pnl-fee),
            "stress_commission_model_bp":str(stress_fee),"net_stress_model_bp":str(pnl-stress_fee),
            "index_gross_bp":str(index),"cash_control_bp":"0","relative_to_index_bp":str(pnl-fee-index),
            "independent_hypothesis_count":0,"trade_enabled":False,
            "source_records":[digest(start),digest(end)],"corporate_review":review}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cli=parser.add_subparsers(dest="action",required=True)
    record=cli.add_parser("capture")
    record.add_argument("--date",required=True)
    record.add_argument("--quotes",type=Path,required=True)
    record.add_argument("--output",type=Path,required=True)
    evaluate=cli.add_parser("compare")
    for k in ("entry","exit","review","document","output"):evaluate.add_argument("--"+k,type=Path,required=True)
    args=parser.parse_args()
    now=datetime.now(timezone.utc)
    if args.action=="capture":
        result=capture(strict_json(args.quotes.read_bytes()),args.date,now)
    else:
        result=compare(strict_json(args.entry.read_bytes()),strict_json(args.exit.read_bytes()),
             strict_json(args.review.read_bytes()),args.document.read_bytes(),now)
    atomic_new(args.output,result)
    print(result["mode"],"sha256",hashlib.sha256(args.output.read_bytes()).hexdigest())


if __name__=="__main__":main()
