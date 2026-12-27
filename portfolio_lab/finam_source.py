"""Two-symbol observation only. REST contract https://api.finam.ru/docs/rest/."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import os
import re
import time

import requests

from .__main__ import parse_time
from .sessions import MSK, digest, windows

PILOT = ("SBER", "GAZP")
ROUTES = {"session": "sessions", "usage": "usage", "GetNewsHistory": "news/history",
          "Clock": "assets/clock", "GetAsset": "assets/{}", "Schedule": "assets/{}/schedule",
          "LastQuote": "instruments/{}/quotes/latest"}
NEED = {"GetNewsHistory": 4, "Clock": 1, "GetAsset": 2, "Schedule": 2, "LastQuote": 2}


def now():
    return datetime.now(timezone.utc)


class Blocked(RuntimeError):
    pass


class Reader:
    def __init__(self):
        self.deadline = time.monotonic() + 35
        self.calls = self.bytes = 0
        self.receipts = []
        self.token = None
        self.allowance = {}

    def _request(self, method, ticker=None, params=None):
        if method not in ROUTES or (ticker not in PILOT if method in ("GetAsset","Schedule","LastQuote")
                                    else ticker is not None):
            raise Blocked("route")
        if self.calls >= 13 or time.monotonic() >= self.deadline:
            raise Blocked("budget")
        path = ROUTES[method].format(f"{ticker}@MISX")
        if method == "session":
            secret = os.getenv("FINAM_API_SECRET")
            if not secret or self.calls:
                raise Blocked("no_session")
            options = dict(json={"secret": secret})
        else:
            if not self.token or (method == "usage" and self.calls != 1):
                raise Blocked("session")
            if method != "usage":
                count, reset = self.allowance.get(method, (0,None))
                if not count or reset <= now():
                    raise Blocked("quota")
                self.allowance[method] = (count-1,reset)
            if params is not None and (method != "GetNewsHistory" or
                    set(params) != {"time_range.from","time_range.to","page_size","cursor","filter.symbols"}):
                raise Blocked("parameters")
            options = dict(headers={"Authorization":"Bearer "+self.token},params=params)
        self.calls += 1
        body = bytearray()
        try:
            with requests.Session() as http:
                http.trust_env = False
                with http.request("POST" if method=="session" else "GET",
                                  "https://api.finam.ru/v1/"+path, **options, timeout=(3,5),
                                  verify=True,stream=True,allow_redirects=False) as response:
                    if response.status_code != 200:
                        raise Blocked("rate_limit" if response.status_code==429 else "http_error")
                    for part in response.iter_content(16384):
                        self.bytes += len(part)
                        if self.bytes > 4_000_000 or len(body)+len(part)>1_000_000 or time.monotonic()>=self.deadline:
                            raise Blocked("budget")
                        body.extend(part)
        except requests.RequestException:
            raise Blocked("network") from None
        if time.monotonic()>=self.deadline:
            raise Blocked("budget")
        data = json.loads(body)
        if not isinstance(data,dict):
            raise Blocked("schema")
        if method != "session":
            self.receipts.append(dict(path=path,received=now().isoformat(),sha256=sha256(body).hexdigest()))
        return data

    def connect(self):
        self.token = self._request("session")["token"]
        if not isinstance(self.token,str) or not self.token.strip():
            raise Blocked("session")
        limits = {}
        for q in self._request("usage")["quotas"]:
            name = q["name"].rsplit("/",1)[-1].rsplit(".",1)[-1]
            if name not in NEED:
                continue
            if (name in limits or not all(re.fullmatch(r"[0-9]{1,12}",q[k]) for k in ("remaining","limit"))
                    or not NEED[name] <= int(q["remaining"]) <= int(q["limit"])
                    or parse_time(q["reset_time"]) <= now()):
                raise Blocked("quota")
            limits[name] = (NEED[name],parse_time(q["reset_time"]))
        if limits.keys()!=NEED.keys():
            raise Blocked("quota")
        self.allowance = limits

    def get_news_history(self,start,end,*,page_size,cursor):
        if page_size!=100 or not isinstance(cursor,str) or len(cursor)>2048 or not start<end<=now():
            raise Blocked("window")
        return self._request("GetNewsHistory",params={
            "time_range.from":start.isoformat().replace("+00:00","Z"),
            "time_range.to":end.isoformat().replace("+00:00","Z"),"page_size":100,
            "cursor":cursor,"filter.symbols":[k+"@MISX" for k in PILOT]})


def number(raw):
    value = raw["value"]
    if not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,10})?",value) or Decimal(value)<=0:
        raise Blocked("decimal")
    return Decimal(value)


def quote(k,isin,asset,schedule,payload,clock,window,moex,previous):
    symbol = k+"@MISX"
    q = payload["quote"]
    if (not isin or any(r["symbol"]!=symbol for r in (schedule,payload,q))
            or [asset[x] for x in ("ticker","mic","board","isin","quote_currency")]!=[k,"MISX","TQBR",isin,"RUB"]):
        raise Blocked("identity")
    lot = number(asset["lot_size"])
    bid,ask = (number(q[x])*100 for x in ("bid","ask"))
    if lot!=int(lot) or bid>ask or bid!=int(bid) or ask!=int(ask):
        raise Blocked("units")
    times = [parse_time(q[x]) for x in ("timestamp","bid_time","ask_time")]
    if (not all(window[0]<=t<window[1] and 0<=(clock-t).total_seconds()<=180 for t in times)
            or max(times)>times[0]):
        raise Blocked("stale_or_future")
    intervals = [r for r in schedule["sessions"] if parse_time(r["interval"]["start_time"])<=min(times)
                 and clock<parse_time(r["interval"]["end_time"])]
    if len(intervals)!=1:
        raise Blocked("schedule")
    result = dict(symbol=symbol,isin=isin,board="TQBR",lot=int(lot),unit="kopeck/share",
                  bid=int(bid),ask=int(ask),at=times[0].isoformat(),bid_time=times[1].isoformat(),
                  ask_time=times[2].isoformat(),session_type=intervals[0]["type"],
                  raw_sizes=[str(number(q[x])) for x in ("bid_size","ask_size")],depth_lots=None)
    if previous:
        for side in ("bid","ask"):
            key = side+"_time"
            if (parse_time(result[key])<parse_time(previous[key]) or
                    result[key]==previous[key] and result[side]!=previous[side]):
                raise Blocked("side_conflict")
        if times[0]<parse_time(previous["at"]):
            raise Blocked("clock_regression")
        if result["at"]==previous["at"]:
            raise Blocked("duplicate" if result==previous else "timestamp_conflict")
    if moex and (abs((parse_time(moex["at"])-times[0]).total_seconds())>3 or
                 any(result[x]!=moex[x] for x in ("isin","lot","bid","ask","board","unit"))):
        raise Blocked("source_disagreement")
    return result


def observe(calendar,identity,market,prior,read_window):
    reader = Reader()
    packet = dict(source="Finam REST v1",receipts=reader.receipts,quotes={},news=dict(complete=False),
                  eligible=False,reasons=["depth_unit_unknown","trading_status_unverified"])
    try:
        end = now()
        window = windows(calendar,parse_time).get(end.astimezone(MSK).date().isoformat())
        if not os.getenv("FINAM_API_SECRET"):
            raise Blocked("secret_absent")
        if not window or not window[0]<=end<window[1]:
            raise Blocked("closed_or_outside_window")
        reader.connect()
        # Adapted from 65fb7d29:portfolio_engine/paper/news_window.py.
        # Newest first, independent cursors, one second boundary overlap.
        deadline = reader.deadline
        reader.deadline = min(deadline,time.monotonic()+20)
        merged = {}
        mid = end-timedelta(hours=3)
        for start,stop in ((mid-timedelta(seconds=1),end),(end-timedelta(hours=6),mid)):
            part = read_window(reader,start,stop,strict=True)
            if not part["complete"]:
                raise Blocked("news_incomplete")
            for row in part["events"]:
                key = row["source"],row["id"]
                old = merged.get(key)
                if old and old["version"]==row["version"] and old!=row:
                    raise Blocked("news_conflict")
                if not old or old["version"]<row["version"]:
                    merged[key] = row
        reader.deadline = deadline
        packet["news"] = dict(complete=True,start=(end-timedelta(hours=6)).isoformat(),
                              end=end.isoformat(),events=[merged[k] for k in sorted(merged)])
        inputs = {k:[reader._request(m,k) for m in ("GetAsset","Schedule","LastQuote")] for k in PILOT}
        clock = parse_time(reader._request("Clock")["timestamp"])
        if not window[0]<=clock<window[1] or not 0<=(now()-clock).total_seconds()<=10:
            raise Blocked("clock")
        packet["clock"] = clock.isoformat()
        for k in PILOT:
            packet["quotes"][k] = quote(k,identity.get(k),*inputs[k],clock,window,
                                        market["quotes"].get(k),prior.get("quotes",{}).get(k))
        packet["status"] = "diagnostic_only"
    except Blocked as exc:
        packet["status"] = str(exc)
    except (KeyError,ValueError,TypeError,ArithmeticError,AttributeError,OverflowError,RecursionError):
        packet["status"] = "schema"
    packet.update(calls=reader.calls,bytes=reader.bytes)
    packet["hash"] = digest(packet)
    return packet
