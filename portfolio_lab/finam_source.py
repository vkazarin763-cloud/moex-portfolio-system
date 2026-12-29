"""Two-symbol observation only. REST contract https://api.finam.ru/docs/rest/."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import os
import re
import time

from http.client import HTTPSConnection, HTTPException
import ssl
from urllib.parse import urlencode

from portfolio_engine.data.finam_news import normalize_news_item

from .sessions import MSK, digest, windows

PILOT = ("SBER", "GAZP")
ROUTES = {"session": "sessions", "usage": "usage", "GetNewsHistory": "news/history",
          "Clock": "assets/clock", "GetAsset": "assets/{}", "Schedule": "assets/{}/schedule",
          "LastQuote": "instruments/{}/quotes/latest"}
NEED = {"GetNewsHistory": 4, "Clock": 1, "GetAsset": 2, "Schedule": 2, "LastQuote": 2}


# Exact qualified names only. Never infer a service from an arbitrary suffix.
ALIASES = {
    "NewsService.getNewsHistory":"GetNewsHistory", "NewsService.GetNewsHistory":"GetNewsHistory",
    "AssetsService.clock":"Clock", "AssetsService.Clock":"Clock",
    "AssetsService.getAsset":"GetAsset", "AssetsService.GetAsset":"GetAsset",
    "AssetsService.schedule":"Schedule", "AssetsService.Schedule":"Schedule",
    "MarketDataService.lastQuote":"LastQuote", "MarketDataService.LastQuote":"LastQuote",
}
RESERVE = 1
LOCAL_SECONDS = 15
QUOTA_REASONS = frozenset({"not_checked","ok","local_deadline","malformed","duplicate",
                           "missing_method","insufficient","invalid_reset","expired_reset",
                           "method_budget","local_timeout","rate_limit"})


def now():
    return datetime.now(timezone.utc)


def parse_time(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("clock")
    return stamp.astimezone(timezone.utc)


def news_window(client,start,end,*,strict=False):
    """Injected authorized Finam reader only. Never obtain credentials here."""
    if not start < end <= now() or end-start > timedelta(hours=6):
        raise ValueError("window")
    events, seen, cursor = {}, set(), ""
    updates = {}
    deadline = time.monotonic()+20
    for _ in range(4):
        if time.monotonic() >= deadline:
            break
        try:
            page = client.get_news_history(start,end,page_size=100,cursor=cursor)
            if not isinstance(page,dict) or not isinstance(page.get("items"),list) or len(page["items"])>100:
                return dict(complete=False)
            cursor = page.get("next_cursor","")
            if not isinstance(cursor,str):
                return dict(complete=False)
            items = [normalize_news_item(row) for row in page["items"]]
        except Blocked as exc:
            if str(exc) in ("network","rate_limit","http_error","budget","quota"):
                raise
            return dict(complete=False)
        except (ValueError,RuntimeError,OSError):
            return dict(complete=False)
        if time.monotonic() >= deadline:
            return dict(complete=False)
        for item,raw in zip(items,page["items"]):
            key = (item.source,item.news_id)
            if strict:
                update = raw.get("updated_at")
                if ((item.published_at and not start<=item.published_at<end)
                        or (update and parse_time(update)>now())
                        or (item.received_at and item.received_at>now())):
                    return dict(complete=False)
                version = (*key,item.version)
                if version in updates and updates[version]!=(item,update):
                    return dict(complete=False)
                updates[version] = (item,update)
            if not item.source or (not item.deleted and (not item.published_at or not start <= item.published_at <= end)):
                return dict(complete=False)
            if not strict and item.received_at and item.received_at > end:
                return dict(complete=False)
            if key in events and item.version == events[key].version and item != events[key]:
                return dict(complete=False)
            if key not in events or item.version > events[key].version:
                events[key] = item
        if not cursor:
            return dict(complete=True,start=start.isoformat(),end=end.isoformat(),
                        events=[dict(source=e.source,id=e.news_id,version=e.version,withdrawn=e.deleted,
                                     published_at=e.published_at.isoformat() if e.published_at else None,
                                     received_at=e.received_at.isoformat() if e.received_at else None,
                                     updated_at=updates.get((e.source,e.news_id,e.version),(None,None))[1],
                                     hash=sha256(repr(e).encode()).hexdigest()) for e in events.values()])
        if cursor in seen:
            break
        seen.add(cursor)
    return dict(complete=False)


class Blocked(RuntimeError):
    pass


class Reader:
    def __init__(self):
        self.deadline = time.monotonic() + 35
        self.calls = self.bytes = 0
        self.receipts = []
        self.token = None
        self.allowance = {}
        self.quota_reason = "not_checked"
        self.missing_reset = 0
        self.stopped = False

    def _deny(self, reason):
        self.stopped = True
        self.quota_reason = reason
        raise Blocked("quota")

    def _request(self, method, ticker=None, params=None):
        if self.stopped:
            raise Blocked("stopped")
        try:
            result = self._send(method,ticker,params)
            if method in NEED:
                self._check_expiry()
            return result
        except Exception as exc:
            self.stopped = True
            if isinstance(exc,Blocked) and str(exc)=="rate_limit":
                self.quota_reason = "rate_limit"
            raise

    def _check_expiry(self):
        if self.missing_reset and time.monotonic() >= self.local_end:
            self._deny("local_timeout")
        if any(reset is not None and reset <= now() for _,reset in self.allowance.values()):
            self._deny("expired_reset")

    def _send(self, method, ticker=None, params=None):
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
                self._check_expiry()
                if not count:
                    self._deny("method_budget")
                self.allowance[method] = (count-1,reset)
            if params is not None and (method != "GetNewsHistory" or
                    set(params) != {"time_range.from","time_range.to","page_size","cursor","filter.symbols"}):
                raise Blocked("parameters")
            options = dict(headers={"Authorization":"Bearer "+self.token},params=params)
        self.calls += 1
        body = bytearray()
        # No URL input, ambient proxies, cookies, redirects or automatic retry.
        conn = HTTPSConnection("api.finam.ru",timeout=5,context=ssl.create_default_context())
        try:
            target = "/v1/"+path
            if method in NEED:
                self._check_expiry()
            if method == "session":
                conn.request("POST",target,body=json.dumps(options["json"]).encode(),
                             headers={"Content-Type":"application/json"})
            else:
                if params:
                    target += "?"+urlencode(params,doseq=True)
                conn.request("GET",target,headers=options["headers"])
            with conn.getresponse() as response:
                if response.status != 200:
                    raise Blocked("rate_limit" if response.status==429 else "http_error")
                while part := response.read1(16384):
                    self.bytes += len(part)
                    if self.bytes > 4_000_000 or len(body)+len(part)>1_000_000 or time.monotonic()>=self.deadline:
                        raise Blocked("budget")
                    body.extend(part)
        except (OSError,HTTPException):
            raise Blocked("network") from None
        finally:
            conn.close()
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
        if not isinstance(self.token,str) or not re.fullmatch(r"[a-zA-Z0-9._~-]{1,8192}",self.token):
            raise Blocked("session")
        # https://api.finam.ru/getting-started/limity-i-vosstanovlenie/guide-limits/
        # A missing reset never implies a refill. Start the local lease before usage.
        self.local_end = time.monotonic() + LOCAL_SECONDS
        quotas = self._request("usage").get("quotas")
        if not isinstance(quotas,list):
            self._deny("malformed")
        limits = {}
        for q in quotas:
            if not isinstance(q,dict) or not isinstance(q.get("name"),str):
                self._deny("malformed")
            name = ALIASES.get(q["name"])
            if name is None:  # unrelated quotas cannot authorize a call
                continue
            if name in limits:
                self._deny("duplicate")
            if not all(isinstance(q.get(k),str) and re.fullmatch(r"[0-9]{1,12}",q[k])
                       for k in ("remaining","limit")):
                self._deny("malformed")
            remaining = int(q["remaining"])
            if remaining > int(q["limit"]):
                self._deny("malformed")
            if remaining < NEED[name] + RESERVE:
                self._deny("insufficient")
            reset = None
            if "reset_time" in q:
                value = q["reset_time"]
                if not isinstance(value,str) or not re.fullmatch(
                        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,9})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",value):
                    self._deny("invalid_reset")
                try:
                    reset = parse_time(value)
                except (ValueError,OverflowError):
                    self._deny("invalid_reset")
            else:
                self.missing_reset += 1
            limits[name] = (NEED[name],reset)
        if limits.keys()!=NEED.keys():
            self._deny("missing_method")
        self.allowance = limits
        self._check_expiry()
        self.quota_reason = "local_deadline" if self.missing_reset else "ok"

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
        reader.deadline = min(reader.deadline,time.monotonic()+(window[1]-end).total_seconds())
        reader.connect()
        packet["quota_ok"] = True
        schedules = {}
        for k in PILOT:
            schedule = reader._request("Schedule",k)
            active = [r for r in schedule["sessions"]
                      if parse_time(r["interval"]["start_time"])<=end<parse_time(r["interval"]["end_time"])]
            if (schedule["symbol"]!=k+"@MISX" or len(active)!=1
                    or not isinstance(active[0]["type"],str) or not active[0]["type"].strip()
                    or re.search("closed|break|halt|auction|clearing|unknown",active[0]["type"],re.I)):
                raise Blocked("schedule")
            schedules[k] = schedule
        packet["schedule_count"] = len(schedules)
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
        inputs = {k:(reader._request("GetAsset",k),schedules[k],reader._request("LastQuote",k))
                  for k in PILOT}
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
    packet.update(calls=reader.calls,bytes=reader.bytes,quota_reason=reader.quota_reason,
                  quota_missing_reset=reader.missing_reset,
                  quota_ok=reader.quota_reason in ("ok","local_deadline"))
    packet["hash"] = digest(packet)
    return packet
