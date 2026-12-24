"""One bounded market-data-only REST batch. No account requests, trading or LLM."""
import argparse,json,os
from datetime import datetime,timedelta,timezone
from urllib.request import Request,urlopen
from urllib.parse import urlencode,quote
from urllib.error import HTTPError
from .model import SYMBOLS, MSK,H,valid,expected_bar,classify

BASE="https://api.finam.ru/v1/"
RESERVE=40

def request(path,token=None,body=None):
    headers={"Accept":"application/json"}
    if token: headers["Authorization"]="Bearer "+token
    if body is not None: headers["Content-Type"]="application/json"
    req=Request(BASE+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
    with urlopen(req,timeout=10) as r:
        return json.load(r)

def number(x):
    if isinstance(x,dict): x=x.get("value")
    v=float(x)
    if not valid(v): raise ValueError("invalid number")
    return v

def parse_bars(raw,cut):
    if not isinstance(raw,list): raise ValueError("bad bars")
    out={}
    for b in raw:
        t=datetime.fromisoformat(b["timestamp"].replace("Z","+00:00"))
        if t.tzinfo is None: raise ValueError("missing timezone")
        t=t.astimezone(MSK)
        if t+H>cut or not 10<=t.hour<=17 or t.weekday()>4: continue
        if t.minute or t.second or t.microsecond: raise ValueError("invalid bar alignment")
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
    if expected_bar(cut) is None:
        return classify({},cut)
    data={}; errors={}; calls=0
    secret=os.environ.get("FINAM_API_SECRET")
    if not secret: raise RuntimeError("missing_secret")
    token=request("sessions",body={"secret":secret}).get("token")
    if not isinstance(token,str) or not token: raise RuntimeError("authentication_unverified")
    q=request("usage",token=token)["quotas"]
    quota=next((int(x["remaining"]) for x in q if x["name"]=="MarketDataService.bars"),None)
    if quota is None or quota < RESERVE+len(SYMBOLS):
        return dict(classify({},cut),reason="quota_unknown_or_reserve_insufficient",bars_calls=0)
    for symbol in SYMBOLS:
        try:
            params=urlencode({"timeframe":"TIME_FRAME_H1","interval.start_time":(cut-timedelta(days=28)).isoformat(),
                              "interval.end_time":cut.isoformat()})
            calls+=1
            r=request("instruments/"+quote(symbol+"@MISX",safe="@")+"/bars?"+params,token=token)
            data[symbol]=parse_bars(r["bars"],cut)
        except HTTPError as e:
            errors[symbol]="HTTP_"+str(e.code)
            if e.code in (401,403,429): break
        except Exception as e:
            errors[symbol]=type(e).__name__
    report=classify(data,cut)
    received=datetime.now(timezone.utc)
    # Classification must be timestamped when data really arrived, not when request began.
    report["as_of"]=received.astimezone(MSK).isoformat()
    if expected_bar(received)!=expected_bar(cut) or received-cut>timedelta(minutes=4):
        report.update(classification_valid=False,regime="UNKNOWN",reason="request_crossed_bar_boundary_or_too_slow")
    report.update(bars_calls=calls,errors=errors,observed_data_until=cut.astimezone(MSK).isoformat())
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--live",action="store_true")
    p.add_argument("--output",default="regime-report.json")
    a=p.parse_args()
    if not a.live: p.error("explicit --live required")
    try:
        report=run()
    except Exception as e:
        report=dict(as_of=datetime.now(MSK).isoformat(),paper_only=True,trading_enabled=False,
                    classification_valid=False,regime="UNKNOWN",reason=type(e).__name__)
    with open(a.output,"w",encoding="utf-8") as f: json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps(report,ensure_ascii=False,allow_nan=False))
    return 0 if report.get("classification_valid") else 1

if __name__=="__main__": raise SystemExit(main())
