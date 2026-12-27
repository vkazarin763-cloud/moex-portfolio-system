"""Private report refresh queue. Archive identity, discovery and verification are distinct."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile, BadZipFile
import json
import importlib.util
import sys
import tempfile
from pathlib import Path
import zlib
import re
import subprocess
from urllib.parse import urlsplit, urlencode

from . import audit
from .sessions import digest

HOSTS = frozenset("""
www.moex.com www.e-disclosure.ru e-disclosure.ru t-technologies.e-disclosure.ru
www.unipro.energy yastatic.net disclosure.skrin.ru investors.fix-price.ru
nornik-upload.storage.yandexcloud.net www.rossetivolga.ru www.uniwagon.com
ir.mts.ru www.novatek.ru polyus.com ir.yandex.ru www.sberbank.com www.x5.ru
nornickel.ru www.mosenergo.ru www.phosagro.ru storage.ir.mts.ru
""".split())
LIMIT = 12


def approved(url):
    p = urlsplit(url)
    return (p.scheme=="https" and p.netloc in HOSTS and not p.fragment
            and not re.search(r"[\\\s\x00-\x1f]",url)
            and (p.netloc!="yastatic.net" or p.path.startswith("/s3/ir-docs/")))


def family(url):
    host = urlsplit(url).netloc
    return "e-disclosure.ru" if host.endswith(".e-disclosure.ru") else host


def catalog(name):
    path = ":portfolio_engine/fundamentals/"+name+".json"
    return json.loads(subprocess.check_output(["git","--no-lazy-fetch","show",audit.REV+path]))


def card_adapter(inv,pin):
    """Load the pinned MOEX card parser with the existing inventory parser."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/"cards.py"
        path.write_bytes(subprocess.check_output(["git","--no-lazy-fetch","show",
            pin+":portfolio_engine/data/moex_disclosure_destinations.py"]))
        spec = importlib.util.spec_from_file_location("cards",path)
        module = importlib.util.module_from_spec(spec)
        name = "portfolio_engine.data.issuer_disclosure_inventory"
        previous = sys.modules.get(name)
        try:
            sys.modules[name] = inv
            spec.loader.exec_module(module)
        finally:
            if previous is None:
                sys.modules.pop(name)
            else:
                sys.modules[name] = previous
    return module


def registry(data,inv,cards):
    rows = data["rows"]
    endpoints = {k:{} for k in data["queue"]}

    def add(k,url,kind,origin,**metadata):
        if url and approved(url):
            endpoints[k].setdefault(url,dict(kind=kind,origin=origin,**metadata))

    for k in endpoints:
        if k in inv.SOURCES:
            add(k,inv.SOURCES[k][0],"index","issuer_disclosure_inventory")
    extra = {}
    for name in ("fresh_primary_catalog_2026_12_25","priority_corporate_catalog",
                 "annual_cash_bridge_catalog","held_cash_bridge_catalog_2026_12_25",
                 "held_financial_sector_catalog","large_issuer_cash_debt_catalog",
                 "remaining_corporate_catalog","grid_public_source_evidence_2026_12_25"):
        items = catalog(name)
        for r in items if isinstance(items,list) else items["filings"]:
            k = r["ticker"]
            if k not in rows or rows[k]["issuer"]!=r["issuer"]:
                continue
            add(k,r.get("listing") or r.get("listing_url"),"index",name)
            if r.get("url"):
                extra[k,r["url"],r["pdf_sha256"]] = r
    for name in ("utility_disclosure_batch","oil_gas_disclosure_batch","interim_2026_sources"):
        items = catalog(name)
        for r in items.get("rows",items.get("issuers",[])):
            k = r["ticker"]
            if k in rows:
                add(k,r.get("index") or r.get("issuer_index_url"),"index",name)
    for k,row in rows.items():
        if not re.fullmatch(r"INN:[0-9]{10,12}",row["issuer"]) or not re.fullmatch(r"[A-Z0-9]{12}",row["isin"]):
            raise ValueError("identity")
        if not endpoints[k]:
            add(k,cards.BASE+"?"+urlencode({"code":row["isin"]}),"card","moex_disclosure_destinations",
                inn=row["issuer"][4:],isin=row["isin"])
        for ref in row["documents"]:
            url,h = ref["source"],ref["pdf"]
            detail = extra.get((k,url,h),{})
            if detail and detail["period"]!=ref["period"]:
                raise ValueError("catalog period mismatch")
            add(k,url,"archive","pinned_ledger",pdf=h,raw=detail.get("raw_sha256"),
                period=ref["period"],unit=ref["unit"],currency=detail.get("currency"),
                scope=detail.get("basis"),listed_date=detail.get("posted") or ref["posted"])
    return endpoints


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS report_history(
      ticker TEXT, url TEXT, at TEXT, due TEXT, outcome TEXT, hash TEXT, result TEXT,
      PRIMARY KEY(ticker,url,at));
    CREATE TABLE IF NOT EXISTS report_members(raw TEXT, pdf TEXT, PRIMARY KEY(raw,pdf));
    CREATE TABLE IF NOT EXISTS report_batches(hash TEXT PRIMARY KEY, data TEXT);
    CREATE INDEX IF NOT EXISTS report_lookup ON report_history(ticker,url,at);
    """)


def state(db):
    latest,blocked,turn = {},{},{}
    for seq,k,url,at,due,outcome,h,raw in db.execute(
            """SELECT rowid,* FROM report_history WHERE rowid IN
               (SELECT max(rowid) FROM report_history GROUP BY ticker,url) ORDER BY rowid"""):
        latest[k,url] = (due,h,json.loads(raw))
        turn[k] = seq
        if outcome in ("403","401","429","503","SSLError","ReadTimeout","ConnectTimeout","ConnectionError"):
            blocked[family(url)] = (due,outcome)
    return latest,blocked,turn


def plans(queue,routes,last,blocked,turn,stamp):
    for k in sorted(queue,key=lambda k:turn.get(k,0)):
        due = []
        for url,meta in routes[k].items():
            if blocked.get(family(url),("",))[0]>stamp:
                continue
            date = last.get((k,url),("",))[0]
            if date<=stamp:
                due.append((date,{"index":0,"candidate":1,"archive":2,"card":3}[meta["kind"]],url))
        if due:
            yield k,min(due)[2]


def pdf_match(body,expected):
    if body.startswith(b"%PDF-"):
        return sha256(body).hexdigest()==expected
    if not body.startswith(b"PK"):
        return False
    try:
        with ZipFile(BytesIO(body)) as z:
            members = z.infolist()
            if len(members)>40 or sum(m.file_size for m in members)>50_000_000:
                return False
            for m in members:
                if (m.filename.startswith("/") or ".." in m.filename.split("/") or "\\" in m.filename
                        or m.flag_bits & 1 or m.compress_type not in (0,8) or m.file_size>25_000_000):
                    return False
            for m in members:
                if m.filename.lower().endswith(".pdf"):
                    pdf = z.read(m)
                    if pdf.startswith(b"%PDF-") and sha256(pdf).hexdigest()==expected:
                        return True
    except (BadZipFile, ValueError, OSError, RuntimeError, EOFError, zlib.error):
        return False
    return False


def check(client,inv,k,url,meta,prior,cards):
    r = client.get(url,21600)
    receipt = client.receipts[url]
    h = receipt["sha256"]
    result = dict(receipt,published_at=None,normalized_verified=False,latest_confirmed=False)
    before = prior[1] if prior else None
    result["changed"] = bool(before and h and before!=h)
    if r.status_code!=200:
        return ("empty_response" if receipt["status"]=="200" else receipt["status"]),result
    if meta["kind"]=="card":
        if "html" not in r.headers["Content-Type"].lower() or len(r.content)>inv.MAX_BYTES:
            return "invalid_card",result
        try:
            card = cards.parse_card(inv.decode_html(r.content,None),meta["inn"],meta["isin"])
        except (ValueError,LookupError):
            return "invalid_card",result
        # No generated URLs or unreviewed destinations enter the network queue.
        result["distributor_ids"] = card["interfax_ids"]
        return card["status"],result
    if meta["kind"]=="index":
        hosts = {urlsplit(url).netloc}
        if k in inv.SOURCES and inv.SOURCES[k][0]==url:
            hosts |= inv.SOURCES[k][1]
        scan = inv.scan(k,(url,hosts),"2026-01-01")
        links = scan["candidates"]
        result["links"] = links
        previous = {c["url"] for c in prior[2].get("links",[])} if prior else set()
        result["added"] = len({c["url"] for c in links}-previous) if prior else None
        return scan["status"],result
    if r.content.startswith(b"%PDF-"):
        if meta["kind"]=="candidate":
            return "candidate_pdf_review",result
        return ("matched_pdf" if h==meta["pdf"] else "changed_pdf_review"),result
    if h and h==meta.get("raw") and pdf_match(r.content,meta["pdf"]):
        return "matched_pdf",result
    if h and h==meta.get("raw"):
        return "matched_container_only",result
    return "unexpected_format",result


def candidates(routes,last):
    for (k,index),(_,_,result) in last.items():
        if k not in routes or routes[k].get(index,{}).get("kind")!="index":
            continue
        for link in result.get("links",[]):
            url = link["url"]
            p = urlsplit(url)
            if (approved(url) and p.netloc==urlsplit(index).netloc and not p.query
                    and (p.path.lower().endswith(".pdf") or
                         (p.netloc=="www.unipro.energy" and re.fullmatch(r"/files/[0-9]+/",p.path)))
                    and ".." not in p.path
                    and any(year>="2026" for year in link["year_tokens"])):
                routes[k].setdefault(url,dict(kind="candidate",origin=index))


def run(client,inv,data,pin):
    db = client.db
    setup(db)
    cards = card_adapter(inv,pin)
    routes = registry(data,inv,cards)
    last,blocked,turn = state(db)
    candidates(routes,last)
    client.report_urls = {url for group in routes.values() for url in group}
    def stamp():
        return datetime.now(timezone.utc).isoformat()
    actions = Counter()
    for k,url in plans(data["queue"],routes,last,blocked,turn,stamp()):
        if sum(actions.values())>=LIMIT or client.calls>=LIMIT:
            break
        meta = routes[k][url]
        prior = last.get((k,url))
        try:
            outcome,result = check(client,inv,k,url,meta,prior,cards)
        except ValueError as exc:
            if str(exc)=="budget_or_denied":
                break
            raise
        result["outcome"] = outcome
        at = result["received"]
        hours = (72 if outcome in ("403","401","SSLError") else
                 12 if outcome in ("429","503") else
                 168 if outcome in ("matched_pdf","matched_container_only","candidate_pdf_review") else
                 12 if outcome=="index_observed" and data["rows"][k]["priority"] in ("recover_primary","complete_ttm")
                 else 24 if outcome=="index_observed" else 6)
        due = (datetime.fromisoformat(at)+timedelta(hours=hours)).isoformat()
        with db:
            db.execute("INSERT INTO report_history VALUES (?,?,?,?,?,?,?)",
                       (k,url,at,due,outcome,result["sha256"],json.dumps(result)))
        actions[outcome] += 1
        last,new_blocks,turn = state(db)
        blocked.update(new_blocks)
    # Index links become eligible for the next batch only.
    candidates(routes,last)
    now = stamp()
    statuses = {}
    outcomes = {}
    for k,url,status in db.execute("""SELECT ticker,url,outcome FROM report_history WHERE rowid IN
            (SELECT max(rowid) FROM report_history GROUP BY ticker,url)"""):
        if url in routes.get(k,{}):
            meta = routes[k][url]
            h = last[k,url][1]
            if status in ("matched_container_only","matched_pdf") and h and h==meta.get("raw") and h!=meta.get("pdf"):
                pair = h,meta["pdf"]
                if not db.execute("SELECT 1 FROM report_members WHERE raw=? AND pdf=?",pair).fetchone():
                    cached = db.execute("SELECT body FROM blobs WHERE hash=?",(h,)).fetchone()
                    if not cached or sha256(cached[0]).hexdigest()!=h or not pdf_match(cached[0],meta["pdf"]):
                        outcomes[k,url] = "matched_container_only"
                        continue
                    with db:
                        db.execute("INSERT OR IGNORE INTO report_members VALUES (?,?)",pair)
                meta["cached_pdf_match"] = True
                status = "matched_pdf"
            outcomes[k,url] = status
    for k,group in routes.items():
        row = data["rows"][k]
        items = {}
        for url,meta in group.items():
            due,_,result = last.get((k,url),(None,None,None))
            hold,reason = blocked.get(family(url),("",None))
            items[url] = dict(meta,outcome=outcomes.get((k,url),"pending"),due=max(due or "",hold) or None,
                              host_block=reason if hold>now else None,last=result)
        statuses[k] = dict(issuer=row["issuer"],isin=row["isin"],priority=row["priority"],
                           endpoints=items,reason="needs_review" if items else "no_approved_route",
                           has_index=any(x["kind"]=="index" for x in items.values()))
    packet = dict(schema="report-sources/1",at=now,pin=pin,catalog=audit.REV,
                  identity=audit.BASE,archive=audit.PINS,rows=statuses)
    fingerprint = digest({k:v for k,v in packet.items() if k!="at"})
    with db:
        db.execute("INSERT OR IGNORE INTO report_batches VALUES (?,?)",(fingerprint,json.dumps(packet)))
    observed = {k for (k,url),(_,_,r) in last.items() if r["status"]=="200" and r["sha256"] and
                routes.get(k,{}).get(url,{}).get("kind") in ("archive","index","candidate")}
    matched = {k for (k,url),code in outcomes.items() if code=="matched_pdf"}
    priorities = Counter(data["rows"][k]["priority"] for k in observed)
    def count(*codes):
        return len({k for (k,_),status in outcomes.items() if status in codes})
    supported = sum(any(m["kind"] in ("archive","index") for m in v.values()) for v in routes.values())
    return dict(mode="reports_only",queued=len(routes),supported=supported,
                with_index=sum(s["has_index"] for s in statuses.values()),
                host_blocked=sum(bool(s["endpoints"]) and all(x["host_block"] for x in s["endpoints"].values())
                                 for s in statuses.values()),
                attempted=len(turn),index_observed=count("index_observed"),matched_pdf=count("matched_pdf"),
                candidate_pdf=count("candidate_pdf_review"),container_only=count("matched_container_only"),
                received_issuers=len(observed),without_response=len(routes)-len(observed),
                without_matched_pdf=len(routes)-len(matched),received_priority=priorities,
                candidate_documents=list(outcomes.values()).count("candidate_pdf_review"),
                matched_documents=list(outcomes.values()).count("matched_pdf"),
                matched_priority=Counter(data["rows"][k]["priority"] for k in matched),
                matched_in_zip=sum(bool(m.get("cached_pdf_match")) for group in routes.values() for m in group.values()),
                card_candidates=count("interfax_candidate"),
                due_now=len(list(plans(data["queue"],routes,last,blocked,turn,now))),
                batch=actions,calls=client.calls,cache_hits=client.hits,latest_verified=0,
                packet_sha256=fingerprint,execution=False)
