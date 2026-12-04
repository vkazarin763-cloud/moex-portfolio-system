#!/usr/bin/env python3
"""Low-volume daily news event collector. Read-only; no broker/order endpoints."""
from __future__ import annotations
import json, os, re, sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
import requests

BASE_URL=os.environ.get("FINAM_API_BASE_URL","https://api.finam.ru").rstrip("/")
TIMEOUT=30
ALIASES={
 "SBER@MISX":["SBER","СБЕР","СБЕРБАНК"],
 "GAZP@MISX":["GAZP","ГАЗПРОМ"],
 "LKOH@MISX":["LKOH","ЛУКОЙЛ"],
 "ROSN@MISX":["ROSN","РОСНЕФТЬ"],
 "NVTK@MISX":["NVTK","НОВАТЭК","НОВАТЕК"],
 "GMKN@MISX":["GMKN","НОРИЛЬСКИЙ НИКЕЛЬ","НОРНИКЕЛЬ"],
 "VTBR@MISX":["VTBR","ВТБ"],
 "MOEX@MISX":["MOEX","МОСКОВСКАЯ БИРЖА","МОСБИРЖА"],
}
def iso(dt):
 return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00","Z")
def parse_ts(value):
 if not value: return None
 try: return datetime.fromisoformat(value.replace("Z","+00:00")).astimezone(timezone.utc)
 except ValueError: return None
def unwrap(v):
 if isinstance(v,dict): v=v.get("value")
 try: return float(v)
 except (TypeError,ValueError): return None
def get(session,path,token,params=None):
 r=session.get(BASE_URL+path,headers={"Authorization":"Bearer "+token},params=params,timeout=TIMEOUT)
 if not r.ok: raise RuntimeError(f"GET {path}: HTTP {r.status_code}: {r.text[:300]}")
 return r.json()
def write(path,obj):
 path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8")
def directly_mentions(item,symbol):
 title=(item.get("title") or "").upper()
 return any(re.search(r"(?<![A-ZА-ЯЁ0-9])"+re.escape(a.upper())+r"(?![A-ZА-ЯЁ0-9])",title) for a in ALIASES[symbol])
def main():
 import argparse
 p=argparse.ArgumentParser()
 p.add_argument("--days",type=int,default=1)
 p.add_argument("--max-events-per-symbol",type=int,default=5)
 p.add_argument("--output-dir",default="event-window-output")
 a=p.parse_args()
 if not 1<=a.days<=2 or not 1<=a.max_events_per_symbol<=10: p.error("days 1-2; max-events-per-symbol 1-10")
 secret=os.environ.get("FINAM_API_SECRET","").strip()
 if not secret: print("FINAM_API_SECRET missing",file=sys.stderr); return 2
 out=Path(a.output_dir); out.mkdir(parents=True,exist_ok=True)
 now=datetime.now(timezone.utc); start=now-timedelta(days=a.days)
 s=requests.Session()
 auth=s.post(BASE_URL+"/v1/sessions",json={"secret":secret},timeout=TIMEOUT)
 if not auth.ok: raise RuntimeError(f"auth HTTP {auth.status_code}: {auth.text[:300]}")
 token=auth.json().get("token")
 if not token: raise RuntimeError("No token in auth response")
 all_news=[]; cursor=""; pages=0
 for _ in range(50):
  q=[("time_range.from",iso(start)),("time_range.to",iso(now)),("page_size","100")]
  if cursor:q.append(("cursor",cursor))
  page=get(s,"/v1/news/history",token,q); pages+=1
  all_news.extend(page.get("items") or [])
  cursor=page.get("next_cursor") or ""
  if not cursor: break
 write(out/"news_raw.json",{"retrieved_at_utc":iso(now),"interval":{"from":iso(start),"to":iso(now)},"pages":pages,"next_cursor_present":bool(cursor),"items":all_news})
 # Select only explicit title mentions and matching linked symbol, newest first; cap requests.
 selected=defaultdict(list)
 for item in sorted(all_news,key=lambda x:x.get("published_at") or "",reverse=True):
  linked=item.get("symbols") or []
  for symbol in ALIASES:
   if symbol in linked and directly_mentions(item,symbol) and len(selected[symbol])<a.max_events_per_symbol:
    selected[symbol].append(item)
 events=[]; requests_ok=0; invalid=0
 for symbol,items in selected.items():
  safe=symbol.replace("@","_")
  for item in items:
   published=parse_ts(item.get("published_at"))
   if not published: invalid+=1; continue
   # Only collect a compact 75-minute M5 window around each event.
   lo=published-timedelta(minutes=10); hi=published+timedelta(minutes=65)
   payload=get(s,f"/v1/instruments/{symbol}/bars",token,{
    "timeframe":"TIME_FRAME_M5","interval.start_time":iso(lo),"interval.end_time":iso(hi)})
   bars=payload.get("bars") or []
   stamps=[b.get("timestamp") for b in bars if b.get("timestamp")]
   bad=0
   for b in bars:
    o,h,l,c=[unwrap(b.get(k)) for k in ("open","high","low","close")]
    if None in (o,h,l,c) or h<max(o,c,l) or l>min(o,c,h): bad+=1
   event_id=f"{safe}_{item.get('source','src')}_{item.get('id','id')}_{item.get('version','1')}"
   write(out/f"{event_id}.json",{"symbol":symbol,"news":item,"window_utc":{"from":iso(lo),"to":iso(hi)},"bars":bars,
     "bar_audit":{"count":len(bars),"duplicate_timestamps":len(stamps)-len(set(stamps)),"invalid_ohlc":bad}})
   events.append({"symbol":symbol,"source":item.get("source"),"id":item.get("id"),"version":item.get("version"),
     "published_at":item.get("published_at"),"title":item.get("title"),"bar_count":len(bars),"invalid_ohlc":bad})
   requests_ok+=1
 summary={"collected_at_utc":iso(now),"requested_days":a.days,"news_items":len(all_news),"news_pages":pages,
  "news_cursor_remaining":bool(cursor),"selected_direct_mention_events":len(events),"bar_requests":requests_ok,
  "events_without_valid_published_at":invalid,"symbols":{k:len(v) for k,v in selected.items()},
  "event_selection":"linked ticker AND explicit company/ticker mention in title; capped per symbol",
  "bar_policy":"M5 only; 10 minutes before through 65 minutes after each selected event; no full-day/full-week candle downloads",
  "timestamp_warning":"Historical received_at is response-formation time, not original live receipt time; use published_at for event alignment.",
  "execution_scope":"READ_ONLY: no account, order, position or execution endpoints"}
 write(out/"summary.json",summary); print(json.dumps(summary,ensure_ascii=False,indent=2)); return 0
if __name__=="__main__": raise SystemExit(main())
