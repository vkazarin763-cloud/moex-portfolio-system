"""Bounded read-only H1 batch for independent market segments."""
import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, quote
from urllib.error import HTTPError

from .model import MSK, H, valid
from .observe import request, number, RESERVE
from .multigroup import ALL_SYMBOLS, EXPIRIES, START_HOUR, FINAL_START_HOUR, current_cut, classify_all, guidance


# Finam H1 history is limited to 30 days; leave a safety margin.
LOOKBACK_DAYS=28

def bars_query(cut):
    return urlencode({"timeframe":"TIME_FRAME_H1","interval.start_time":(cut-timedelta(days=LOOKBACK_DAYS)).isoformat(),
                      "interval.end_time":cut.isoformat()})


def parse_bars(raw, now):
    if not isinstance(raw,list): raise ValueError("bad bars")
    out={}
    for b in raw:
        t=datetime.fromisoformat(b["timestamp"].replace("Z","+00:00"))
        if t.tzinfo is None: raise ValueError("missing timezone")
        t=t.astimezone(MSK)
        if t+H>now or t.weekday()>4 or not START_HOUR<=t.hour<=FINAL_START_HOUR: continue
        if t.minute or t.second or t.microsecond: raise ValueError("invalid alignment")
        try:
            if number(b["volume"])<=0: continue
            p=number(b["close"])
        except (TypeError,KeyError,ValueError):
            continue
        if t in out: raise ValueError("duplicate bar")
        out[t]=p
    return out


def run():
    cut=datetime.now(timezone.utc)
    if current_cut(cut) is None:
        return classify_all({},cut)
    eligible=[s for s in ALL_SYMBOLS if s not in EXPIRIES or (EXPIRIES[s]-cut.astimezone(MSK).date()).days>7]
    data={};errors={};calls=0
    secret=os.environ.get("FINAM_API_SECRET")
    if not secret: raise RuntimeError("missing_secret")
    token=request("sessions",body={"secret":secret}).get("token")
    if not isinstance(token,str) or not token: raise RuntimeError("authentication_unverified")
    q=request("usage",token=token)["quotas"]
    quota=next((int(x["remaining"]) for x in q if x["name"]=="MarketDataService.bars"),None)
    if quota is None or quota < RESERVE+len(eligible):
        result=classify_all({},cut)
        return dict(result,reason="quota_unknown_or_reserve_insufficient",bars_calls=0)
    for symbol in eligible:
        if datetime.now(timezone.utc)-cut>timedelta(minutes=3,seconds=40):
            errors[symbol]="time_budget"
            break
        try:
            params=bars_query(cut)
            calls+=1
            r=request("instruments/"+quote(symbol,safe="@")+"/bars?"+params,token=token)
            if r.get("symbol",symbol)!=symbol: raise ValueError("identity_mismatch")
            data[symbol]=parse_bars(r["bars"],cut)
        except HTTPError as e:
            errors[symbol]="HTTP_"+str(e.code)
            if e.code in (400,401,403,429): break
        except Exception as e:
            errors[symbol]=type(e).__name__
    report=classify_all(data,cut)
    received=datetime.now(timezone.utc)
    report["as_of"]=received.astimezone(MSK).isoformat()
    for group in report["groups"].values():
        group["as_of"]=report["as_of"]
    if current_cut(received)!=current_cut(cut) or received-cut>timedelta(minutes=4):
        for group in report["groups"].values():
            group.update(classification_valid=False,regime="UNKNOWN",strategy_guidance=guidance("UNKNOWN"),
                         reason="request_crossed_bar_boundary_or_too_slow")
        report["valid_groups"]=0
    report.update(bars_calls=calls,errors=errors,observed_data_until=cut.astimezone(MSK).isoformat())
    return report


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--live",action="store_true")
    p.add_argument("--output",default="regime-v2-report.json")
    a=p.parse_args()
    if not a.live: p.error("explicit --live required")
    try:
        report=run()
    except Exception as e:
        report=classify_all({},datetime.now(timezone.utc))
        report.update(reason=type(e).__name__,valid_groups=0)
    with open(a.output,"w",encoding="utf-8") as f: json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps(report,ensure_ascii=False,allow_nan=False))
    return 0 if report.get("valid_groups",0)>0 else 1

if __name__=="__main__": raise SystemExit(main())
