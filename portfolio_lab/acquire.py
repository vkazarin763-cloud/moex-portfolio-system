"""Bounded public collection. Does not import trading, account or storage clients."""
import argparse
from collections import Counter
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from hashlib import sha256
import importlib
import importlib.util
import sys
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time
from types import SimpleNamespace
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

import requests
import portfolio_engine.fundamentals as fundamentals
from portfolio_engine.data.finam_news import normalize_news_item
from portfolio_engine.data.moex_iss import MoexISSError, DEFAULT_ISS_URL
from . import audit
from .cycle import batch, benchmarks
from .private import workspace
from .sessions import MSK, windows, digest
from .__main__ import parse_time

PIN = "5b0d2eb970f4778ab4bac7a4254bd91bbb13c707"
RSS = "https://www.moex.com/export/news.aspx?cat=200"
HOSTS = {"ir.mts.ru","www.novatek.ru","polyus.com","www.sberbank.com","nornickel.ru","www.moex.com","iss.moex.com","storage.ir.mts.ru","www.x5.ru","ir.yandex.ru",
         "www.unipro.energy","investors.fix-price.ru","www.rossetivolga.ru","www.uniwagon.com",
         "nornik-upload.storage.yandexcloud.net","yastatic.net","disclosure.skrin.ru"}
LIMIT = 12


def utc():
    return datetime.now(timezone.utc)


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS blobs(hash TEXT PRIMARY KEY, body BLOB);
    CREATE TABLE IF NOT EXISTS reads(url TEXT, at TEXT, status TEXT, hash TEXT, media TEXT);
    CREATE TABLE IF NOT EXISTS packets(hash TEXT PRIMARY KEY, data TEXT);
    CREATE INDEX IF NOT EXISTS by_url ON reads(url,at);
    """)


class Deferred(ValueError):
    pass


class Public:
    def __init__(self, db):
        self.db = db
        self.calls = self.hits = 0
        self.end = time.monotonic()+85
        self.denied = set()
        self.receipts = {}

    def get(self, url, ttl=0, **kwargs):
        p = urlsplit(url)
        if p.scheme != "https" or p.netloc not in HOSTS:
            raise ValueError("destination")
        old = self.db.execute("SELECT at,status,hash,media FROM reads WHERE url=? ORDER BY at DESC LIMIT 1",
                              (url,)).fetchone()
        if old and old[1] != "200":
            ttl = max(ttl, 900)
        if old and 0 <= (utc()-parse_time(old[0])).total_seconds() < ttl:
            at,status,h,media = old
            self.hits += 1
            body = self.db.execute("SELECT body FROM blobs WHERE hash=?",(h,)).fetchone()[0] if h else b""
            if h and sha256(body).hexdigest() != h:
                raise ValueError("cache integrity")
        else:
            if self.calls >= LIMIT or time.monotonic() >= self.end or p.netloc in self.denied:
                raise Deferred("budget_or_denied")
            self.calls += 1
            status, media, body = "transport_error","",b""
            try:
                with requests.Session() as http:
                    http.trust_env = False
                    with http.get(url, timeout=(4,8), stream=True, allow_redirects=False,
                                  proxies=requests.utils.get_environ_proxies(url),
                                  verify=os.getenv("REQUESTS_CA_BUNDLE") or True) as response:
                        status = str(response.status_code)
                        if status == "200":
                            media = response.headers.get("Content-Type","")
                            buf = bytearray()
                            for part in response.iter_content(65536):
                                if len(buf)+len(part)>25_000_000 or time.monotonic()>self.end:
                                    raise ValueError("budget")
                                buf.extend(part)
                            body = bytes(buf)
            except (requests.RequestException, ValueError) as exc:
                status = type(exc).__name__
            at = utc().isoformat()
            h = sha256(body).hexdigest() if body else None
            with self.db:
                if h:
                    self.db.execute("INSERT OR IGNORE INTO blobs VALUES (?,?)",(h,body))
                self.db.execute("INSERT INTO reads VALUES (?,?,?,?,?)",(url,at,status,h,media))
        if status in ("403","SSLError"):
            self.denied.add(p.netloc)
        self.receipts[url] = dict(received=at,status=status,sha256=h)
        r = requests.Response()
        r.status_code = 200 if status=="200" and h else 503
        r.headers["Content-Type"] = media
        r._content, r._content_consumed = body, True
        return r

    def _get(self,path,params):
        url = requests.Request("GET",DEFAULT_ISS_URL+"/"+path,params={"iss.meta":"off",**params}).prepare().url
        r = self.get(url)
        if r.status_code != 200:
            raise MoexISSError("provider")
        return r.json()


def primary(client):
    # Run the original registry in this one-shot CLI with only its HTTP transport replaced.
    files = ("distribution_model.py","shared_cashflow_research.py","primary_cashflow_refresh.py",
             "x5_primary_refresh.py","ydex_primary_inventory.py","primary_refresh_registry.py",
             "mts_cashflow_evidence_2026_12_20.json","x5_conditional_equity_evidence_2026_12_20.json",
             "ydex_cashflow_evidence_2026_12_20.json")
    with tempfile.TemporaryDirectory() as tmp:
        for name in files:
            (Path(tmp)/name).write_bytes(subprocess.check_output(
                ["git","--no-lazy-fetch","show",PIN+":portfolio_engine/fundamentals/"+name],
                stderr=subprocess.DEVNULL))
        fundamentals.__path__.insert(0,tmp)
        try:
            registry = importlib.import_module("portfolio_engine.fundamentals.primary_refresh_registry")
            for adapter in registry.ADAPTERS.values():
                adapter.__globals__["requests"] = SimpleNamespace(get=lambda url,**kw:client.get(url,21600))
            rows = registry.build()["rows"]
        finally:
            fundamentals.__path__.remove(tmp)
            for file in files:
                if file.endswith(".py"):
                    key = file[:-3]
                    module = sys.modules.get(fundamentals.__name__+"."+key)
                    if module and Path(module.__file__).parent == Path(tmp):
                        sys.modules.pop(module.__name__)
                        if getattr(fundamentals,key,None) is module:
                            delattr(fundamentals,key)
    for k,r in rows.items():
        r.update(scope={"MTSS":"consolidated_ex_4G","X5":"pre_IFRS16_adjusted",
                        "YDEX":"consolidated_cash_flow"}[k],latest_confirmed=False,
                 published_at=None, period_candidate="2026-09-30",
                 unit_candidate="billion RUB" if k=="YDEX" else "million RUB")
    return rows


def discovery(client):
    # Use main's index parser with the same bounded transport as the registry.
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp)/"inventory.py"
        file.write_bytes(subprocess.check_output(["git","--no-lazy-fetch","show",
            PIN+":portfolio_engine/data/issuer_disclosure_inventory.py"],stderr=subprocess.DEVNULL))
        spec = importlib.util.spec_from_file_location("inventory",file)
        inv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(inv)

    def fetch(url,hosts):
        r = client.get(url,21600)
        if r.status_code!=200 or "html" not in r.headers["Content-Type"] or len(r.content)>inv.MAX_BYTES:
            raise ValueError("index unavailable")
        return url,r.content,inv.decode_html(r.content,None)
    inv.fetch = fetch
    results = {k:inv.scan(k,inv.SOURCES[k],"2026-01-01") for k in ("MTSS","YDEX","PLZL","NVTK")}
    releases = []
    url = "https://ir.yandex.ru/press-releases?year="+str(utc().year)
    try:
        _,_,html = fetch(url,None)
        links = inv.Links()
        links.feed(html)
        for href,label in links.links:
            match = re.fullmatch(r"/press-releases[?]year=(\d{4})&id=(\d{2}-\d{2}-\d{4})-\d+",href)
            if match and len(label)>30:
                day = datetime.strptime(match[2],"%d-%m-%Y").date()
                if str(day.year)==match[1] and day <= utc().astimezone(MSK).date():
                    releases.append(dict(id=href,revision=digest(label),label=label[:300],
                                         publication_date=day.isoformat(),published_at=None))
    except ValueError:
        pass
    return results,list({r["id"]:r for r in releases}.values())[:100]


def news_window(client,start,end,*,strict=False):
    """Injected authorized Finam reader only. Never obtain credentials here."""
    if not start < end <= utc() or end-start > timedelta(hours=6):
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
        except (ValueError,RuntimeError,requests.RequestException):
            return dict(complete=False)
        if time.monotonic() >= deadline:
            return dict(complete=False)
        for item,raw in zip(items,page["items"]):
            key = (item.source,item.news_id)
            if strict:
                update = raw.get("updated_at")
                if ((item.published_at and not start<=item.published_at<end)
                        or (update and parse_time(update)>utc())
                        or (item.received_at and item.received_at>utc())):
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


def headlines(client):
    r = client.get(RSS,900)
    if r.status_code != 200 or b"<!ENTITY" in r.content.upper():
        return []
    events = []
    try:
        for node in ET.fromstring(r.content).findall("./channel/item")[:200]:
            key = node.findtext("guid") or node.findtext("link")
            at = parsedate_to_datetime(node.findtext("pubDate"))
            if key and at.tzinfo and at <= utc():
                events.append(dict(id=key,published=at.isoformat(),revision=sha256(ET.tostring(node)).hexdigest()))
    except (ET.ParseError,ValueError,TypeError):
        return []
    return events


def market(client,symbols,calendar,identity):
    now = utc()
    days = windows(calendar,parse_time)
    day = now.astimezone(MSK).date().isoformat()
    window = days.get(day)
    active = bool(window and window[0] <= now < window[1])
    result = dict(session="in_window" if active else "outside_window",quotes={},indices={},
                  depth_unit="unconfirmed",execution_ready=False)
    if day in days and window is None:
        result["session"] = "closed"
    for key,reader in (("quotes",lambda:batch(client,symbols,identity=identity)),("indices",lambda:benchmarks(client))):
        try:
            data = reader()
            result[key+"_provider"] = "response"
            end = utc()
            if not active or end >= window[1]:
                continue
            if key == "quotes":
                for k,q in data.items():
                    if (type(q["lot"]) is int and q["lot"]>0 and 0<q["bid"]<=q["ask"]
                            and window[0]<=parse_time(q["at"])<=end
                            and (end-parse_time(q["at"])).total_seconds()<=180):
                        q["unit"] = "kopeck/share"
                        result[key][k] = q
            else:
                for k,t in data["observed"].items():
                    if window[0]<=parse_time(t)<=end and (end-parse_time(t)).total_seconds()<=180:
                        result[key][k] = dict(at=t,centipoints=data[k])
        except (MoexISSError,KeyError,TypeError,ValueError,AttributeError,ArithmeticError):
            result[key+"_provider"] = "unavailable_or_invalid"
    return result


def finam_reference(rows,identity,now):
    result = {}
    for row in rows:
        k,mic = row["symbol"].split("@")
        if (k in result or mic != "MISX" or row["exchange"]!=mic or row["currency"]!="RUB"
                or not identity.get(k) or identity[k]!=row["isin"] or type(row["lot_size"]) is not int
                or row["lot_size"]<=0 or row["tick_size"]<=0 or row["last"]<=0):
            raise ValueError("Finam identity or unit mismatch")
        age = (now-parse_time(row["as_of"])).total_seconds()
        if age < 0:
            raise ValueError("future quote")
        result[k] = dict(at=row["as_of"],age_s=age,stale=age>180,execution_ready=False,
                         reason="no_board_or_book",sha256=digest(row))
    return result


def collect(db,root,calendar,offset,news_reader=None,finam=None,finam_live=False,observer=None):
    setup(db)
    client = Public(db)
    data = audit.audit(root)
    symbols = list(dict.fromkeys(["SBER","GAZP"]+data["queue"]))
    identity = audit.reference()[1]
    extra = finam_reference(finam or [],identity,utc())
    reports = primary(client)
    news = headlines(client)
    quotes = market(client,symbols,calendar,identity)
    indexes,releases = discovery(client)
    checks = {}
    jobs = {}
    for k in data["queue"]:
        for a in data["rows"][k]["documents"]:
            if urlsplit(a["source"]).netloc in HOSTS:
                jobs.setdefault(a["pdf"],(k,a))
    previous = db.execute("SELECT data FROM packets ORDER BY rowid DESC LIMIT 1").fetchone()
    prior = json.loads(previous[0]) if previous else {}
    live = {}
    if finam_live:
        from .finam_source import observe
        latest = {}
        for raw, in db.execute("SELECT data FROM packets ORDER BY rowid DESC LIMIT 64"):
            for k,row in json.loads(raw).get("pilot",{}).get("quotes",{}).items():
                latest.setdefault(k,row)
            if len(latest)==2:
                break
        live = (observer or observe)(calendar,identity,quotes,dict(quotes=latest),news_window)
    old = {r["id"]:r["revision"] for r in prior.get("issuer_releases",[])}
    changed = sum(r["id"] in old and old[r["id"]] != r["revision"] for r in releases)
    if offset is None:
        last = dict(db.execute("SELECT url,MAX(at) FROM reads GROUP BY url"))
        selected = sorted(jobs.items(),key=lambda pair:last.get(pair[1][1]["source"],""))[:1]
    else:
        selected = list(jobs.items())[offset:offset+1]
    for h,(k,a) in selected:
        try:
            r = client.get(a["source"],21600)
        except Deferred:
            checks[h] = dict(ticker=k,state="deferred")
            continue
        checks[h] = dict(ticker=k,period=a["period"],source=a["source"],
                         state="unavailable" if r.status_code!=200 else
                         "matched" if sha256(r.content).hexdigest()==h else "changed_review")
    # Follow only links also present in the reviewed main document inventory.
    discovered = {}
    checkpoint = json.loads(subprocess.check_output(["git","--no-lazy-fetch","show",
        audit.REV+":portfolio_engine/data/primary_document_checkpoint_2026_12_20.json"]))
    for item in checkpoint["rows"]:
        if item["ticker"]!="PLZL" or item["status"]!="pdf_candidate_hashed":
            continue
        url = item["url"]
        if client.calls>=LIMIT or not any(c["url"]==url for c in indexes["PLZL"]["candidates"]):
            continue
        try:
            response = client.get(url,21600)
        except Deferred:
            continue
        discovered[url] = (response.content.startswith(b"%PDF-") and
                           sha256(response.content).hexdigest()==item["sha256"])
    end = utc()
    window = news_window(news_reader,end-timedelta(hours=6),end) if news_reader else dict(complete=False)
    queue = {k:dict(issuer=r["issuer"],isin=r["isin"],priority=r["priority"],
                    archive_refs=len(r["documents"]),latest_confirmed=False,
                    discovery=indexes.get(k,{}).get("status","no_supported_index"))
             for k,r in data["rows"].items()}
    packet = dict(version=1,pilot=live,finam_reference=extra,discovered=discovered,queue=queue,finam=window,indexes=indexes,issuer_releases=releases,pin=PIN,at=utc().isoformat(),reports=reports,checks=checks,
                  universe=symbols,market=quotes,news=news,news_complete=window["complete"],receipts=client.receipts)
    fingerprint = digest(packet)
    with db:
        db.execute("INSERT OR IGNORE INTO packets VALUES (?,?)",(fingerprint,json.dumps(packet)))
    matched = set()
    for data_json, in db.execute("SELECT data FROM packets ORDER BY rowid DESC LIMIT 64"):
        matched.update(h for h,r in json.loads(data_json)["checks"].items() if r["state"]=="matched")
    return dict(mode="acquisition_only",pilot_status=live.get("status","disabled"),
                pilot_calls=live.get("calls",0),pilot_quotes=len(live.get("quotes",{})),
                pilot_news_complete=live.get("news",{}).get("complete",False),
                pilot_reasons=live.get("reasons",[]),reference_count=len(extra),reference_stale=sum(x["stale"] for x in extra.values()),index_pdf_matches=sum(discovered.values()),recent_matched=len(matched),as_of=packet["at"],packet_sha256=fingerprint,
                queued=len(data["queue"]),supported_documents=len(jobs),requested_symbols=len(symbols),
                primary={k:v["evidence_grade"] for k,v in reports.items()},
                historical_checks=Counter(v["state"] for v in checks.values()),
                indexes={k:len(v["candidates"]) for k,v in indexes.items()},issuer_releases=len(releases),
                public_news=len(news),news_complete=window["complete"],revised_labels=changed,session=quotes["session"],
                fresh_quotes=len(quotes["quotes"]),fresh_indices=len(quotes["indices"]),
                providers=[quotes[k+"_provider"] for k in ("quotes","indices")],
                responses=Counter(r["status"] for r in client.receipts.values()),
                calls=client.calls,cache_hits=client.hits,admitted=0,execution=False)


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--private",type=Path,required=True)
    p.add_argument("--offset",type=int,choices=range(68))
    p.add_argument("--finam-reference",type=Path)
    p.add_argument("--finam-live",action="store_true")
    args = p.parse_args()
    # Keep inherited API credentials out of git subprocesses and public collectors.
    secret = os.environ.pop("FINAM_API_SECRET",None)

    def isolated(*inputs):
        from .finam_source import observe
        try:
            if secret:
                os.environ["FINAM_API_SECRET"] = secret
            return observe(*inputs)
        finally:
            os.environ.pop("FINAM_API_SECRET",None)

    cal = json.loads(Path(__file__).with_name("december-observation.json").read_bytes())
    with workspace(args.private) as folder, sqlite3.connect(folder/"sources.sqlite") as db:
        print(json.dumps(collect(db,args.archive,cal,args.offset,finam_live=args.finam_live,observer=isolated,finam=json.loads(args.finam_reference.read_bytes()) if args.finam_reference else None)))
