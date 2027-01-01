"""Private single-host Portfolio budget. Adapted from artifact_privacy/budget.py
at 1bca20643564d99a8b7bdec72e7d2bb1f9b98ffa. No network or automatic bootstrap.
"""
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from zoneinfo import ZoneInfo


def check(ok):
    if not ok:
        raise ValueError("budget unavailable")


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,allow_nan=False,
                             separators=(",",":")).encode()).hexdigest()


def safe(path, directory=False):
    s=path.lstat()
    check(s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==(0o700 if directory else 0o600))
    check(stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink==1)


@contextmanager
def database(root):
    check(root.is_absolute() and root.resolve()==root)
    safe(root,True)
    path=root/"budget.sqlite"
    safe(path)
    for suffix in ("-journal","-wal","-shm"):
        side=Path(str(path)+suffix)
        if os.path.lexists(side):
            safe(side)
    db=sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=4)
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    finally:
        db.close()


def initialize(root):
    check(root.is_absolute() and root.resolve()==root)
    root.mkdir(mode=0o700)
    os.close(os.open(root/"budget.sqlite",os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
    with database(root) as db:
        db.execute("CREATE TABLE clock(last INTEGER)")
        db.execute("INSERT INTO clock VALUES(0)")
        db.execute("CREATE TABLE windows(pin TEXT PRIMARY KEY, stop INTEGER)")
        db.execute("CREATE TABLE slots(slot TEXT PRIMARY KEY, owner TEXT UNIQUE)")
        db.execute("""CREATE TABLE attempts(
             id TEXT PRIMARY KEY, pin TEXT, slot TEXT, stamp INTEGER, reserved INTEGER,
             charged INTEGER, outcome TEXT, actual INTEGER, expires INTEGER, validated TEXT)""")
        db.execute("CREATE INDEX rolling ON attempts(stamp)")


def slot_key(now):
    t=datetime.fromtimestamp(now,ZoneInfo("Europe/Moscow"))
    minute=t.hour*60+t.minute
    for h in (7,11,16,21):
        if 0<=minute-(h*60+30)<40:
            return t.strftime("%Y%m%d-")+str(h).zfill(2)+"30"
    raise ValueError("outside planning slot")


def reserve(payload, validator):
    backend=os.environ.get("PORTFOLIO_BUDGET_BACKEND","")
    if backend=="postgres":
        from . import postgres_budget
        return postgres_budget.reserve(payload,validator)
    check(backend in ("","local") and not os.getenv("GITHUB_ACTIONS"))
    env=os.environ
    root=Path(env["PORTFOLIO_BUDGET_ROOT"])
    pin=env["PORTFOLIO_POLICY_SHA256"]
    path=root/"policy.json"
    safe(root,True)
    safe(path)
    with path.open("rb") as f:
        raw=f.read(8193)
    check(len(raw)<=8192 and sha256(raw).hexdigest()==pin)
    policy=json.loads(raw)
    check(policy["provider"]=="groq" and policy["model"]==payload["model"]
          and policy["billing"]=="free_only" and re.fullmatch("[a-f0-9]{64}",policy["receipt"]))
    for field in ("start","known","stop","calls","tokens","rpm","tpm"):
        check(type(policy[field]) is int and policy[field]>0)
    check(policy["start"]<=policy["known"]<policy["stop"]<=policy["start"]+86400)
    owner=env["PORTFOLIO_CYCLE"]
    source=env["PORTFOLIO_EVIDENCE_SHA256"]
    check(re.fullmatch("[a-f0-9]{64}",source) and re.fullmatch("[A-Za-z0-9_-]{1,80}",owner))
    known=int(env["PORTFOLIO_EVIDENCE_AT"])
    expiry=int(env["PORTFOLIO_EVIDENCE_UNTIL"])
    # UTF-8 byte ceiling plus template overhead, not a chars/4 estimate.
    bound=len(json.dumps(payload,ensure_ascii=False).encode())+512+payload["max_tokens"]
    with database(root) as db:
        now=int(time.time())
        slot=slot_key(now)
        check(slot==env["PORTFOLIO_SLOT"] and policy["known"]<=now<policy["stop"])
        check(known<=now<expiry<=known+300)
        last,=db.execute("SELECT last FROM clock").fetchone()
        check(now>=last)
        db.execute("UPDATE clock SET last=?",(now,))
        previous=db.execute("SELECT pin,stop FROM windows ORDER BY stop DESC LIMIT 1").fetchone()
        if previous is None or previous[0]!=pin:
            check(not previous or policy["start"]>=previous[1])
            db.execute("INSERT INTO windows VALUES(?,?)",(pin,policy["stop"]))
        db.execute("INSERT OR IGNORE INTO slots VALUES(?,?)",(slot,digest(owner)))
        check(db.execute("SELECT owner FROM slots WHERE slot=?",(slot,)).fetchone()==(digest(owner),))
        key=digest(["groq/v1",slot,payload,source,validator.__module__,validator.__qualname__])
        # No stored answer past its original TTL; keep the request tombstone.
        db.execute("UPDATE attempts SET validated=NULL WHERE validated IS NOT NULL AND expires<=?",(now,))
        old=db.execute("SELECT expires,validated FROM attempts WHERE id=?",(key,)).fetchone()
        if old:
            check(old[1] is not None and now<old[0])
            return root,key,json.loads(old[1])
        check(not db.execute("SELECT 1 FROM attempts WHERE pin=? AND outcome IN ('429','overrun')",
                             (pin,)).fetchone())
        for where,param,calls,tokens in (
                ("stamp>=?",now-86400,60,150000),("slot=?",slot,15,37500),
                ("pin=?",pin,policy["calls"],policy["tokens"]),
                ("stamp>=?",now-60,policy["rpm"],policy["tpm"])):
            count,total=db.execute("SELECT count(*),coalesce(sum(charged),0) FROM attempts WHERE "+where,
                                   (param,)).fetchone()
            check(count<calls and total+bound<=tokens)
        db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,NULL,NULL,?,NULL)",
                   (key,pin,slot,now,bound,bound,min(expiry,policy["stop"],now+180)))
    return root,key,None


def settle(ticket,status,usage=None,validated=None):
    root,key,_=ticket
    if not isinstance(root,Path):
        from . import postgres_budget
        return postgres_budget.settle(root,status,usage,validated)
    actual=None
    if status==200 and type(usage) is dict:
        a,b,c=(usage.get(k) for k in ("prompt_tokens","completion_tokens","total_tokens"))
        if all(type(n) is int and n>0 for n in (a,b,c)) and a+b==c:
            actual=c
    with database(root) as db:
        now=int(time.time())
        reserved,stamp,expires,outcome=db.execute(
            "SELECT reserved,stamp,expires,outcome FROM attempts WHERE id=?",(key,)).fetchone()
        check(outcome is None)
        last,=db.execute("SELECT last FROM clock").fetchone()
        check(now>=last)
        db.execute("UPDATE clock SET last=?",(now,))
        label="429" if status==429 else "unknown"
        cached=None
        if actual is not None:
            label="overrun" if actual>reserved else "ok"
            if label=="ok" and stamp<=now<expires and validated is not None:
                cached=json.dumps(validated,allow_nan=False)
        db.execute("UPDATE attempts SET outcome=?,charged=?,actual=?,validated=? WHERE id=?",
                   (label,actual or reserved,actual,cached,key))
    return cached is not None
