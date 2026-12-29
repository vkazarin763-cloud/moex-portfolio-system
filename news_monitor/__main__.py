"""Private offline shadow observer. No transport, credentials or execution."""
import argparse
from contextlib import closing
from hashlib import sha256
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
TOPICS = dict(default="дефолт|банкрот", sanctions="санкци", halt="приостанов|возобновлен",
              issuance="эмисси|размещени", reporting="отчет|мсфо|рсбу|выручк|прибыл",
              dividend="дивиденд", guidance="прогноз|гайденс", corporate="слияни|поглощен|выкуп|реорганиз")


def require(ok, code):
    if not ok:
        raise ValueError(code)


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,allow_nan=False).encode()).hexdigest()


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS checkpoint(manifest TEXT PRIMARY KEY, until INTEGER, checked INTEGER);
    CREATE TABLE IF NOT EXISTS budget(day INTEGER PRIMARY KEY, used INTEGER);
    CREATE TABLE IF NOT EXISTS versions(source TEXT,id INTEGER,v INTEGER,hash TEXT,pub TEXT,
        received TEXT,known INTEGER, PRIMARY KEY(source,id,v));
    CREATE TABLE IF NOT EXISTS review(source TEXT,id INTEGER,symbol TEXT,v INTEGER,
        reason TEXT,known INTEGER,PRIMARY KEY(source,id,symbol));
    CREATE INDEX IF NOT EXISTS latest ON review(known DESC,source,id,symbol);
    """)


def ingest(db, raw, symbols, start, end, now):
    for k in ("id","version"):
        require(type(raw[k]) in (str,int) and re.fullmatch("[1-9][0-9]{0,17}",str(raw[k])), "identity")
    require(type(raw.get("received_at")) in (int,str),"time")
    require(isinstance(raw["source"],str) and raw["source"].strip() and len(raw["source"])<=100,"source")
    e=normalize_news_item(raw)
    require(e.received_at and start<=e.received_at.timestamp()<end and
            (e.deleted or e.published_at) and
            (not e.published_at or e.published_at<=e.received_at),"time")
    src=sha256(e.source.encode()).hexdigest()
    key=src,e.news_id
    content=digest([e.title,e.text,e.deleted,sorted(e.symbols),e.url,str(e.published_at),e.source_version])
    existing=db.execute("SELECT hash FROM versions WHERE source=? AND id=? AND v=?",
                        (*key,e.version)).fetchone()
    if existing:
        require(existing[0]==content,"version_conflict")
        return 0,1
    db.execute("INSERT INTO versions VALUES(?,?,?,?,?,?,?)",
               (*key,e.version,content,str(e.published_at),str(e.received_at),now))
    if db.execute("SELECT 1 FROM versions WHERE source=? AND id=? AND v>? LIMIT 1",
                  (*key,e.version)).fetchone():
        return 0,0
    old={r[0] for r in db.execute("SELECT symbol FROM review WHERE source=? AND id=?",key)}
    matched=set(e.symbols)&symbols.keys()
    require(e.deleted or (e.title+e.text).strip(),"invalid_page")
    text=(e.title+" "+e.text).lower().replace("ё","е")
    topic=next((k for k,p in TOPICS.items() if re.search(p,text)),None)
    if not matched and not old and (topic or e.deleted or not e.symbols):
        raise ValueError("unmapped_material")
    affected=old | (matched if topic or e.deleted else set())
    for symbol in affected:
        reason="withdrawn" if e.deleted else ("revision" if symbol in old else topic)
        db.execute("INSERT OR REPLACE INTO review VALUES(?,?,?,?,?,?)",
                   (*key,symbol,e.version,reason,now))
    return len(affected),0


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
            for raw in sorted(rows,key=lambda r:int(r["version"])):
                n,d=ingest(db,raw,symbols,start,end,now)
                alerts+=n
                duplicates+=d
            require(time.monotonic()<deadline,"timeout")
            db.execute("DELETE FROM budget WHERE day<?",(day-7,))
            db.execute("INSERT OR REPLACE INTO checkpoint VALUES(?,?,?)",(universe,end,now))
            db.execute("DELETE FROM versions WHERE known<? AND (source,id) NOT IN (SELECT source,id FROM review)",
                       (now-7*86400,))
        until=end
        status="offline_complete" if end==now else "catch_up"
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError) as exc:
        safe="quota_unknown daily_cap timeout unavailable size rate_limit coverage cursor partial version_conflict unmapped_material time concurrent_change".split()
        status=str(exc) if str(exc) in safe else "invalid_page"
        alerts=duplicates=0
    pending=db.execute("SELECT count(*) FROM review").fetchone()[0]
    latest=[]
    for src,i,s,v,reason,t in db.execute("SELECT * FROM review ORDER BY known DESC,source,id,symbol LIMIT 10"):
        role=symbols[s]
        latest.append(dict(ref=digest([src,i,v,s]),role=role,reason=reason,known_at=t,
                           action="block_shadow_entry" if role=="WATCH" else "review_requested"))
    used=db.execute("SELECT used FROM budget WHERE day=?",(day,)).fetchone()
    return dict(manifest=pin,status=status,until=until,lag_s=now-until,alerts=alerts,duplicates=duplicates,
                pending=pending,latest=latest,calls=calls,used_today=used[0] if used else 0,
                daily_cap=daily,run_cap=CAP,llm_calls=0,trade_enabled=False,confirmed_events=0,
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
        name="demo.sqlite" if args.demo else "shadow.sqlite"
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
