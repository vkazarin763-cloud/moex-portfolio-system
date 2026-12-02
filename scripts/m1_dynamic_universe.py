#!/usr/bin/env python3
"""M1 dynamic MOEX universe scan: public ISS only, read-only, no credentials/orders."""
from __future__ import annotations
import csv, json, sys, time
try:
    from scripts.moex_iss_tls import create_iss_ssl_context
except ModuleNotFoundError:  # direct execution: python scripts/m1_dynamic_universe.py
    from moex_iss_tls import create_iss_ssl_context
import urllib.error, urllib.parse, urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any

BASE = "https://iss.moex.com/iss"
UA = "moex-portfolio-system-m1-universe/0.2"
FROM = (date.today() - timedelta(days=35)).isoformat()
TILL = date.today().isoformat()
MAX_CATALOGUE = 5000
MAX_SHARE_PROBES = 150
MAX_FUTURE_PROBES = 30
ALLOWED_SHARE_TYPES = {"common_share", "preferred_share"}

class IssError(RuntimeError): pass

def get_json(path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    q={"iss.meta":"off"}
    if params: q.update(params)
    req=urllib.request.Request(f"{BASE}{path}?{urllib.parse.urlencode(q)}", headers={"User-Agent":UA})
    last_error=None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req,timeout=25,context=create_iss_ssl_context()) as response:
                payload=json.loads(response.read().decode("utf-8"))
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
            last_error=e
            if attempt < 2: time.sleep(1.5*(attempt+1))
    else:
        raise IssError(f"ISS request error after 3 attempts: {last_error}") from last_error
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

def sample_candidates(items:list[dict[str,Any]], cap:int)->list[dict[str,Any]]:
    """Deterministic, evenly spaced catalogue sample; avoids first-page ticker bias."""
    if len(items)<=cap: return list(items)
    if cap<=1: return [items[0]]
    indices=[round(i*(len(items)-1)/(cap-1)) for i in range(cap)]
    return [items[i] for i in indices]

def is_equity_share_type(value:str)->bool:
    return value.strip().lower() in ALLOWED_SHARE_TYPES

def classify_share(item:dict[str,Any])->dict[str,Any]:
    path=f"/securities/{urllib.parse.quote(item['symbol'],safe='')}.json"
    payload=get_json(path,{"iss.only":"description","description.columns":"name,title,value"})
    metadata={str(r.get("name","")).upper():str(r.get("value") or "") for r in rows(payload,"description")}
    sec_type=metadata.get("TYPE","").strip().lower()
    return {**item,"instrument_type":sec_type,"instrument_group":metadata.get("GROUP",""),
        "instrument_type_name":metadata.get("TYPENAME",""),"instrument_group_name":metadata.get("GROUPNAME",""),
        "classification_verified":bool(sec_type)}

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

def probe(item:dict[str,Any])->dict[str,Any]:
    path=(f"/engines/{item['engine']}/markets/{item['market']}/boards/{item['board']}"
          f"/securities/{urllib.parse.quote(item['symbol'],safe='')}/candles.json")
    try:
        rs=rows(get_json(path,{"from":FROM,"till":TILL,"interval":"24","candles.columns":"begin,open,high,low,close,volume"}),"candles")
        ok,reason,avgvol,avgturnover,last=validate_candles(rs)
        return {**item,"eligible":ok,"reason":reason,"candles":len(rs),"avg_daily_volume":round(avgvol,4),"avg_daily_turnover":round(avgturnover,2),"last_candle":last}
    except IssError as e:
        return {**item,"eligible":False,"reason":str(e),"candles":0,"avg_daily_volume":0,"avg_daily_turnover":0,"last_candle":""}

def main()->int:
    universe=[]
    for category, args in [("share",("stock","shares","TQBR")),("future",("futures","forts","RFUD"))]:
        found=discover(*args)
        print(f"Catalogue {category}: {len(found)}")
        for x in found: x["category"]=category
        universe.extend(found)
    checked=[]; skipped=[]; candle_probed=0; classification_checked=0
    for category, cap in (("share",MAX_SHARE_PROBES),("future",MAX_FUTURE_PROBES)):
        candidates=[x for x in universe if x["category"]==category]
        selected=sample_candidates(candidates,cap)
        print(f"Selected {category} sample: {len(selected)} / {len(candidates)}")
        for item in selected:
            if category=="share":
                classification_checked+=1
                try:
                    item=classify_share(item)
                except IssError as e:
                    checked.append({**item,"eligible":False,"reason":f"classification failed: {e}","candles":0,
                        "avg_daily_volume":0,"avg_daily_turnover":0,"last_candle":""})
                    continue
                if not item["classification_verified"]:
                    checked.append({**item,"eligible":False,"reason":"unverified security type","candles":0,
                        "avg_daily_volume":0,"avg_daily_turnover":0,"last_candle":""})
                    continue
                if not is_equity_share_type(item["instrument_type"]):
                    checked.append({**item,"eligible":False,"reason":f"excluded non-share security type: {item['instrument_type']}","candles":0,
                        "avg_daily_volume":0,"avg_daily_turnover":0,"last_candle":""})
                    continue
            checked.append(probe(item)); candle_probed+=1
        skipped.extend({**x,"eligible":False,"reason":"not sampled (M1 scan cap)","candles":0,
            "avg_daily_volume":0,"avg_daily_turnover":0,"last_candle":""} for x in candidates if x not in selected)
    eligible=[x for x in checked if x["eligible"]]
    report={"run_date":date.today().isoformat(),"source":BASE,"read_only":True,
        "catalogue_count":len(universe),"classification_checked_count":classification_checked,
        "candle_probed_count":candle_probed,"probed_count":candle_probed,
        "eligible_count":len(eligible),"eligible":eligible,"checked":checked,
        "not_probed_count":len(skipped),"not_probed":skipped,
        "selection_note":"M1 uses a deterministic evenly spaced catalogue sample under its probe cap; this is not an exhaustive universe scan."}
    out=Path("reports"); out.mkdir(parents=True,exist_ok=True)
    (out/"m1_universe.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    with (out/"m1_universe.csv").open("w",newline="",encoding="utf-8") as f:
        fields=["category","symbol","name","engine","market","board","instrument_type","instrument_group",
            "instrument_type_name","instrument_group_name","classification_verified","eligible","reason","candles",
            "avg_daily_volume","avg_daily_turnover","last_candle"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(checked+skipped)
    print(f"Classified {classification_checked} shares | candle probes {candle_probed} | eligible {len(eligible)} | deferred {len(skipped)}")
    for x in eligible: print(json.dumps(x,ensure_ascii=False))
    if not eligible: print("RESULT: FAIL — no eligible instruments found",file=sys.stderr); return 1
    print("RESULT: PASS — dynamic catalogue scan and data-quality eligibility report saved")
    return 0
if __name__=="__main__":
    try: raise SystemExit(main())
    except IssError as e: print(f"RESULT: FAIL — {e}",file=sys.stderr); raise SystemExit(1)
