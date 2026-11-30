#!/usr/bin/env python3
"""M1 dynamic MOEX universe scan: public ISS only, read-only, no credentials/orders."""
from __future__ import annotations
import csv, json, ssl, sys
import urllib.error, urllib.parse, urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any

BASE = "https://iss.moex.com/iss"
UA = "moex-portfolio-system-m1-universe/0.1"
FROM = (date.today() - timedelta(days=35)).isoformat()
TILL = date.today().isoformat()
MAX_CATALOGUE = 5000
MAX_SHARE_PROBES = 150
MAX_FUTURE_PROBES = 30

class IssError(RuntimeError): pass

def get_json(path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    q={"iss.meta":"off"}
    if params: q.update(params)
    req=urllib.request.Request(f"{BASE}{path}?{urllib.parse.urlencode(q)}", headers={"User-Agent":UA})
    try:
        with urllib.request.urlopen(req,timeout=25,context=ssl.create_default_context()) as response:
            payload=json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise IssError(f"ISS request error: {e}") from e
    if not isinstance(payload,dict): raise IssError("Unexpected response JSON")
    return payload

def rows(payload: dict[str,Any], block: str) -> list[dict[str,Any]]:
    table=payload.get(block)
    if not isinstance(table,dict) or not isinstance(table.get("columns"),list) or not isinstance(table.get("data"),list):
        raise IssError(f"Missing/invalid table {block}")
    return [dict(zip(table["columns"],r)) for r in table["data"] if isinstance(r,list)]

def discover(engine:str, market:str, board:str) -> list[dict[str,Any]]:
    path=f"/engines/{engine}/markets/{market}/boards/{board}/securities.json"
    out=[]; start=0
    while start<MAX_CATALOGUE:
        page=rows(get_json(path,{"securities.columns":"SECID,SHORTNAME","start":str(start),"securities.limit":"1000"}),"securities")
        if not page: break
        for r in page:
            secid=str(r.get("SECID","")).strip()
            if secid: out.append({"symbol":secid,"name":str(r.get("SHORTNAME") or ""),"engine":engine,"market":market,"board":board})
        start+=len(page)
        if len(page)<1000: break
    return out

def validate_candles(candle_rows:list[dict[str,Any]]) -> tuple[bool,str,float,float,str]:
    if not candle_rows: return False,"no candles",0.0,0.0,""
    dates=[]; volumes=[]; turnovers=[]
    for r in candle_rows:
        try:
            o,h,l,c=map(float,(r["open"],r["high"],r["low"],r["close"]))
            v=float(r.get("volume") or 0)
        except (KeyError,TypeError,ValueError): return False,"invalid/missing OHLCV",0.0,0.0,""
        if min(o,h,l,c)<=0 or l>min(o,c) or h<max(o,c) or l>h or v<0:
            return False,"invalid OHLC range/volume",0.0,0.0,""
        dates.append(str(r.get("begin",""))[:10]); volumes.append(v); turnovers.append(c*v)
    unique=len(set(dates))
    if unique!=len(dates): return False,"duplicate candle dates",0.0,0.0,max(dates)
    latest=max(dates)
    avgvol=sum(volumes)/len(volumes); avgturnover=sum(turnovers)/len(turnovers)
    if latest < (date.today()-timedelta(days=10)).isoformat():
        return False,"stale daily candles",avgvol,avgturnover,latest
    return True,f"{len(candle_rows)} valid; latest {latest}",avgvol,avgturnover,latest

def probe(item:dict[str,Any]) -> dict[str,Any]:
    path=f"/engines/{item['engine']}/markets/{item['market']}/boards/{item['board']}/securities/{urllib.parse.quote(item['symbol'],safe='')}/candles.json"
    try:
        rs=rows(get_json(path,{"from":FROM,"till":TILL,"interval":"24","candles.columns":"begin,open,high,low,close,volume"}),"candles")
        ok,reason,avgvol,avgturnover,last=validate_candles(rs)
        return {**item,"eligible":ok,"reason":reason,"candles":len(rs),"avg_daily_volume":round(avgvol,4),"avg_daily_turnover":round(avgturnover,2),"last_candle":last}
    except IssError as e:
        return {**item,"eligible":False,"reason":str(e),"candles":0,"avg_daily_volume":0,"avg_daily_turnover":0,"last_candle":""}

def main()->int:
    print("M1 DYNAMIC UNIVERSE — READ ONLY / PUBLIC ISS")
    universe=[]
    for category, args in [("share",("stock","shares","TQBR")),("future",("futures","forts","RFUD"))]:
        found=discover(*args)
        print(f"Catalogue {category}: {len(found)}")
        for x in found: x["category"]=category
        universe.extend(found)
    checked=[]; skipped=[]
    for category, cap in (("share",MAX_SHARE_PROBES),("future",MAX_FUTURE_PROBES)):
        candidates=[x for x in universe if x["category"]==category]
        print(f"Candle probes {category}: {min(cap,len(candidates))} / {len(candidates)}")
        for item in candidates[:cap]:
            checked.append(probe(item))
        skipped.extend({**x,"eligible":False,"reason":"not candle-probed (M1 scan cap)","candles":0,"avg_daily_volume":0,"avg_daily_turnover":0,"last_candle":""} for x in candidates[cap:])
    eligible=[x for x in checked if x["eligible"]]
    report={"run_date":date.today().isoformat(),"source":BASE,"read_only":True,"catalogue_count":len(universe),"probed_count":len(checked),"eligible_count":len(eligible),"eligible":eligible,"checked":checked,"not_probed_count":len(skipped),"not_probed":skipped}
    out=Path("reports"); out.mkdir(parents=True,exist_ok=True)
    (out/"m1_universe.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    with (out/"m1_universe.csv").open("w",newline="",encoding="utf-8") as f:
        fields=["category","symbol","name","engine","market","board","eligible","reason","candles","avg_daily_volume","avg_daily_turnover","last_candle"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(checked+skipped)
    print(f"Probed {len(checked)} | eligible {len(eligible)} | deferred {len(skipped)}")
    for x in eligible: print(json.dumps(x,ensure_ascii=False))
    if not eligible: print("RESULT: FAIL — no eligible instruments found",file=sys.stderr); return 1
    print("RESULT: PASS — dynamic catalogue scan and data-quality eligibility report saved")
    return 0
if __name__=="__main__":
    try: raise SystemExit(main())
    except IssError as e: print(f"RESULT: FAIL — {e}",file=sys.stderr); raise SystemExit(1)
