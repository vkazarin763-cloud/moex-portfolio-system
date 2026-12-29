"""Private offline shadow observer. No transport, credentials or execution."""
import argparse
from datetime import datetime
from contextlib import closing
from hashlib import sha256
from itertools import islice
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

from portfolio_engine.data.finam_news import normalize_news_item

CAP = 4
OVERLAP = 3600
TOPICS = dict(license=r"(?:отозв|отзыв|приостанов|аннулир|лишен).{0,90}лиценз|лиценз.{0,90}(?:отозв|отзыв|приостанов|аннулир|лишен)",
              default="дефолт|банкрот", sanctions="санкци", halt="приостанов|возобновлен",
              issuance="эмисси|размещени", reporting="отчет|мсфо|рсбу|выручк|прибыл",
              dividend="дивиденд", guidance="прогноз|гайденс", corporate="слияни|поглощен|выкуп|реорганиз|дроблени|консолидаци|сплит")


def require(ok, code):
    if not ok:
        raise ValueError(code)


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,allow_nan=False).encode()).hexdigest()


def setup(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='versions'").fetchone():
        require(db.execute("PRAGMA user_version").fetchone()==(2,),"legacy")
    db.executescript("""
    BEGIN IMMEDIATE;
    PRAGMA user_version=2;
    CREATE TABLE IF NOT EXISTS quarantine(hash TEXT PRIMARY KEY,reason TEXT,known INTEGER);
    CREATE TABLE IF NOT EXISTS conflicts(source TEXT,id INTEGER,v INTEGER,PRIMARY KEY(source,id,v));
    CREATE TABLE IF NOT EXISTS gaps(source TEXT,id INTEGER,PRIMARY KEY(source,id));
    CREATE TABLE IF NOT EXISTS links(source TEXT,id INTEGER,symbol TEXT,PRIMARY KEY(source,id,symbol));
    CREATE TABLE IF NOT EXISTS priority(source TEXT,id INTEGER,rank INTEGER,PRIMARY KEY(source,id));
    CREATE TABLE IF NOT EXISTS checkpoint(manifest TEXT PRIMARY KEY, until INTEGER, checked INTEGER);
    CREATE TABLE IF NOT EXISTS budget(day INTEGER PRIMARY KEY, used INTEGER);
    CREATE TABLE IF NOT EXISTS versions(source TEXT,id INTEGER,v INTEGER,hash TEXT,pub TEXT,
        received TEXT,known INTEGER, PRIMARY KEY(source,id,v));
    CREATE TABLE IF NOT EXISTS review(source TEXT,id INTEGER,symbol TEXT,v INTEGER,
        reason TEXT,known INTEGER,PRIMARY KEY(source,id,symbol));
    CREATE INDEX IF NOT EXISTS latest ON review(known DESC,source,id,symbol);
    COMMIT;
    """)


def topic_for(e):
    text=(e.title+" "+e.text).lower().replace("ё","е")
    topic=next((k for k,p in TOPICS.items() if re.search(p,text)),None)
    if topic and re.search(r"\b(не|нет|без|никогда|отрица\w*|опровер\w*|слух\w*|возмож\w*|риск\w*|если)\b|\?",text):
        return "ambiguous"
    return topic


def identity(raw):
    for k in ("id","version"):
        require(type(raw[k]) in (str,int) and re.fullmatch("[1-9][0-9]{0,17}",str(raw[k])), "identity")
    src=raw["source"]
    require(isinstance(src,str) and src.strip()==src and 0<len(src)<=100,"source")
    return sha256(src.encode()).hexdigest(),int(raw["id"]),int(raw["version"])


def ingest(db,raw,symbols,start,end,now):
    src,i,v=identity(raw)
    key=src,i
    for field in ("published_at","received_at"):
        t=raw.get(field)
        if t is None and field=="published_at" and raw.get("deleted") is True:
            continue
        require(type(t) is int or (isinstance(t,str) and re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)",t)),"time")
    require(type(raw.get("source_version",0)) is int and raw.get("source_version",0)>=0,"identity")
    e=normalize_news_item(raw)
    require(e.received_at and start<=e.received_at.timestamp()<end and
            (not e.published_at or e.published_at<=e.received_at),"time")
    require("known_at" not in raw,"time")  # first observation belongs to this scanner
    require(e.deleted or (e.title+e.text).strip(),"invalid_page")
    content=digest(raw)
    existing=db.execute("SELECT hash FROM versions WHERE source=? AND id=? AND v=?",
                        (*key,v)).fetchone()
    if existing:
        require(existing[0]==content,"version_conflict")
        return 0,1
    old={r[0] for r in db.execute("SELECT symbol FROM links WHERE source=? AND id=?",key)}
    matched=set(e.symbols)
    require((matched and matched<=symbols.keys()) or (not matched and e.deleted and old),
            "unmapped_material")
    require(not old or not matched or old==matched,"identity_change")
    for other,received in db.execute("SELECT v,received FROM versions WHERE source=? AND id=?",key):
        prior=datetime.fromisoformat(received)
        require((other<v and prior<=e.received_at) or (other>v and prior>=e.received_at),"time")
    db.execute("INSERT INTO versions VALUES(?,?,?,?,?,?,?)",
               (*key,v,content,str(e.published_at),str(e.received_at),now))
    # Require contiguous version history for offline completeness only.
    count,highest=db.execute("SELECT count(*),max(v) FROM versions WHERE source=? AND id=?",key).fetchone()
    if count!=highest:
        db.execute("INSERT OR IGNORE INTO gaps VALUES(?,?)",key)
    else:
        db.execute("DELETE FROM gaps WHERE source=? AND id=?",key)
    for symbol in sorted(matched):
        db.execute("INSERT OR IGNORE INTO links VALUES(?,?,?)",(*key,symbol))
    if db.execute("SELECT 1 FROM versions WHERE source=? AND id=? AND v>? LIMIT 1",
                  (*key,v)).fetchone():
        return 0,0
    topic=topic_for(e)
    reason="withdrawn" if e.deleted else "revision" if old or v>1 else topic
    if not reason:
        return 0,0
    db.execute("INSERT OR REPLACE INTO priority VALUES(?,?,?)",(*key,rank(topic,reason)))
    for symbol in sorted(old|matched):
        db.execute("INSERT OR REPLACE INTO review VALUES(?,?,?,?,?,?)",
                   (*key,symbol,v,reason,now))
    return len(old|matched),0


def rank(topic,reason):
    if topic in ("license","default","halt") or reason=="withdrawn":
        return 0
    if topic=="ambiguous":
        return 2
    return 1 if topic in ("reporting","issuance","corporate","dividend","sanctions") or reason=="revision" else 3


def merge(db,rows,symbols,start,end,now):
    groups={}
    alerts=duplicates=0
    issues=set()

    def isolate(reason,hashes):
        issues.add(reason)
        for h in hashes:
            db.execute("INSERT OR IGNORE INTO quarantine VALUES(?,?,?)",(h,reason,now))

    for raw in rows:
        h=digest(raw)
        try:
            key=identity(raw)
        except (ValueError,TypeError,KeyError):
            isolate("identity",[h])
            continue
        variants=groups.setdefault(key,{})
        duplicates+=int(h in variants)
        variants[h]=raw
    for key,variants in sorted(groups.items()):
        prior=db.execute("SELECT hash FROM versions WHERE source=? AND id=? AND v=?",key).fetchone()
        if len(variants)>1 or (prior and prior[0] not in variants):
            db.execute("INSERT OR IGNORE INTO conflicts VALUES(?,?,?)",key)
        if db.execute("SELECT 1 FROM conflicts WHERE source=? AND id=? AND v=?",key).fetchone():
            isolate("version_conflict",variants)
            continue
        try:
            n,d=ingest(db,next(iter(variants.values())),symbols,start,end,now)
            alerts+=n
            duplicates+=d
        except (KeyError,ValueError,TypeError,OverflowError,OSError) as exc:
            reason=str(exc)
            isolate(reason if reason in ("time","unmapped_material","identity_change") else "invalid_page",variants)
    return alerts,duplicates,min(issues,default=None)


def pending_rows(db,symbols):
    for src,i,s,v,reason,t in db.execute("""
        SELECT r.* FROM review r JOIN priority p USING(source,id)
        ORDER BY p.rank,r.known DESC,r.source,r.id,r.symbol"""):
        role=symbols[s]
        yield s,dict(ref=digest([src,i,v,s]),role=role,reason=reason,known_at=t,
                     action="block_shadow_entry" if role=="WATCH" else "review_requested")


def watch_packet(db,symbols,symbol):
    """Private projection only. Never emit clearance from offline coverage."""
    require(symbol in symbols,"identity")
    items=[row for key,row in pending_rows(db,symbols) if key==symbol]
    return dict(news_status="event_watch",recent_news_status="unavailable",
                pending_refs=items,trade_enabled=False)


def scan(db,m,pin,fetch,now,daily=0):
    """fetch receives a bounded read request. Only reviewed offline fixture adapters here."""
    require(digest(m)==pin and set(m)=={"schema","start","expires","assets"}
            and m["schema"]=="news-shadow/1","manifest")
    require(type(now) is int and type(m["start"]) is int and type(m["expires"]) is int
            and 0<m["start"]<now<=m["expires"]<=m["start"]+86400,"stale")
    require(1<=len(m["assets"])<=100,"size")
    symbols={}
    for a in m["assets"]:
        require(set(a)=={"ticker","symbol","role"} and re.fullmatch("[A-Z][A-Z0-9]{0,11}",a["ticker"])
                and a["symbol"]==a["ticker"]+"@MISX" and a["symbol"] not in symbols
                and a["role"] in ("LONG","SHORT","WATCH"),"identity")
        symbols[a["symbol"]]=a["role"]
    setup(db)
    prior=db.execute("SELECT * FROM checkpoint").fetchone()
    universe=digest(symbols)
    if prior:
        require(prior[1]>=m["start"] and prior[0]==universe and prior[2]<=now,"manifest_or_clock_change")
    until=prior[1] if prior else m["start"]
    start=max(m["start"],until-OVERLAP)
    end=min(now,until+3600)
    day=now//86400
    calls=duplicates=alerts=0
    cursor=""
    seen=set()
    deadline=time.monotonic()+15
    status="unknown"
    rows=[]
    try:
        for _ in range(CAP):
            require(type(daily) is int and daily>0,"quota_unknown")
            require(time.monotonic()<deadline,"timeout")
            # Commit before calling the adapter. A crash consumes the slot.
            with db:
                db.execute("INSERT OR IGNORE INTO budget VALUES(?,0)",(day,))
                require(db.execute("UPDATE budget SET used=used+1 WHERE day=? AND used<?",
                                   (day,daily)).rowcount,"daily_cap")
            calls+=1
            try:
                page=fetch(start,end,tuple(sorted(symbols)),cursor,min(4,deadline-time.monotonic()))
            except Exception:
                raise ValueError("unavailable") from None
            require(time.monotonic()<deadline,"timeout")
            require(len(json.dumps(page,allow_nan=False).encode())<=500000,"size")
            require(page.get("status")!=429,"rate_limit")
            require(page.get("status")==200 and page.get("complete") is True and
                    page["window"]==[start,end] and page["axis"]=="received_at"
                    and page["symbols"]==sorted(symbols) and page["cursor"]==cursor,"coverage")
            require(isinstance(page["items"],list) and len(page["items"])<=100,"size")
            rows.extend(page["items"])
            cursor=page["next_cursor"]
            require(isinstance(cursor,str) and len(cursor)<=512 and cursor not in seen,"cursor")
            if not cursor:
                break
            seen.add(cursor)
        require(not cursor,"partial")
        with db:
            db.execute("BEGIN IMMEDIATE")
            require(db.execute("SELECT * FROM checkpoint").fetchone()==prior,"concurrent_change")
            alerts,duplicates,issue=merge(db,rows,symbols,start,end,now)
            require(time.monotonic()<deadline,"timeout")
            db.execute("DELETE FROM budget WHERE day<?",(day-7,))
            if db.execute("SELECT 1 FROM quarantine LIMIT 1").fetchone():
                status=issue or "quarantine_pending"
            elif db.execute("SELECT 1 FROM gaps LIMIT 1").fetchone():
                status="version_gap"
            else:
                until=end
                status="offline_complete" if end==now else "catch_up"
            db.execute("INSERT OR REPLACE INTO checkpoint VALUES(?,?,?)",(universe,until,now))
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError) as exc:
        safe="quota_unknown daily_cap timeout unavailable size rate_limit coverage cursor partial version_conflict unmapped_material time concurrent_change".split()
        status=str(exc) if str(exc) in safe else "invalid_page"
        alerts=duplicates=0
    pending=db.execute("SELECT count(*) FROM review").fetchone()[0]
    latest=[row for _,row in islice(pending_rows(db,symbols),10)]
    quarantined=db.execute("SELECT count(*) FROM quarantine").fetchone()[0]
    used=db.execute("SELECT used FROM budget WHERE day=?",(day,)).fetchone()
    return dict(manifest=pin,status=status,until=until,lag_s=now-until,alerts=alerts,duplicates=duplicates,
                pending=pending,latest=latest,omitted=pending-len(latest),quarantined=quarantined,calls=calls,used_today=used[0] if used else 0,
                daily_cap=daily,run_cap=CAP,llm_calls=0,trade_enabled=False,confirmed_events=0,
                coverage="offline_complete" if status=="offline_complete" else "unknown",
                live_coverage="unknown",shadow_blocked=status!="offline_complete" or bool(pending))


def demo():
    now=1800000000
    m=dict(schema="news-shadow/1",start=now-900,expires=now+3600,
           assets=[dict(ticker="TEST",symbol="TEST@MISX",role="SHORT")])
    page=dict(status=200,complete=True,axis="received_at",window=[now-900,now],
              cursor="",next_cursor="",symbols=["TEST@MISX"],items=[
                  dict(source="fixture",id=i,version=1,title="Дивиденды",symbols=["TEST@MISX"],
                       published_at=now-100,received_at=now-10) for i in range(1,4)])
    return m,page,now


def load(path,pin):
    with path.open("rb") as f:
        data=f.read(2100001)
    require(len(data)<=2100000 and sha256(data).hexdigest()==pin,"receipt")
    def unique(pairs):
        require(len(pairs)==len(dict(pairs)),"duplicate")
        return dict(pairs)
    return json.loads(data,object_pairs_hook=unique)


def main():
    import fcntl
    p=argparse.ArgumentParser()
    p.add_argument("--private",type=Path,required=True)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo",action="store_true")
    mode.add_argument("--manifest",type=Path)
    p.add_argument("--manifest-pin")
    p.add_argument("--batch",type=Path)
    p.add_argument("--batch-pin")
    p.add_argument("--daily",type=int,default=0)
    args=p.parse_args()
    os.umask(0o077)
    if args.demo:
        m,page,now=demo()
        pages=iter([page])
        daily=4
    else:
        m=load(args.manifest,args.manifest_pin)
        batch=load(args.batch,args.batch_pin)
        now=batch["at"]
        require(0<=time.time()-now<=1800,"stale")
        require(batch["manifest_sha256"]==args.manifest_pin and 1<=len(batch["pages"])<=CAP
                and batch["pages"][-1]["next_cursor"]=="" and
                all(p["next_cursor"] for p in batch["pages"][:-1]),"batch")
        pages=iter(batch["pages"])
        daily=args.daily
    root=args.private
    root.mkdir(mode=0o700,exist_ok=True)
    fd=os.open(root,os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        require(info.st_uid==os.getuid() and not info.st_mode&0o077,"private")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        require(not {"demo.sqlite","shadow.sqlite"}.intersection(os.listdir(fd)),"legacy")
        name="demo-v2.sqlite" if args.demo else "shadow-v2.sqlite"
        for child in os.listdir(fd):
            st=os.stat(child,dir_fd=fd,follow_symlinks=False)
            require(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid()
                    and st.st_nlink==1 and not st.st_mode&0o077,"private")
        with closing(sqlite3.connect(f"/proc/self/fd/{fd}/{name}")) as db:
            report=scan(db,m,digest(m),lambda *_:next(pages),now,daily)
        print(json.dumps(report,sort_keys=True))
        return 0 if report["status"]=="offline_complete" else 3
    finally:
        os.close(fd)


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit("offline_input_or_storage_blocked") from None
