"""Manual preview only. No broker, notification or credential imports."""
from contextlib import contextmanager
from datetime import timedelta
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import time

PIN = "bdc3b11f42bab2d6204a5b3cdfb0c8809f89f88c"
STRATEGY = "adaptive-test-v1"


def offline(event, args):
    if event.startswith("socket."):
        raise PermissionError("offline only")


def load():
    root = Path(__file__).resolve().parents[1] / "adaptive"
    def git(*args):
        return subprocess.check_output(["git","-C",str(root),*args],
            stderr=subprocess.DEVNULL,timeout=5).decode().strip()
    if (git("rev-parse","HEAD") != PIN or git("status","--porcelain","--ignored","--untracked-files=all",
                                               "--","allocation","portfolio_engine")):
        raise ValueError("untrusted checkout")
    sys.addaudithook(offline)
    sys.path.insert(0,str(root))
    from allocation import planner
    from allocation import __main__ as demo
    return planner, demo


def safe(path, directory=False):
    s = path.lstat()
    if (s.st_uid != os.getuid() or stat.S_IMODE(s.st_mode) != (0o700 if directory else 0o600)
            or not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink==1)):
        raise ValueError("private path")


@contextmanager
def journal(root, init=False):
    if not root.is_absolute() or root.resolve()!=root:
        raise ValueError("path")
    if init:
        root.mkdir(mode=0o700)
    safe(root,True)
    path = root/"test.sqlite"
    if init:
        os.close(os.open(path,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_RDWR,0o600))
    safe(path)
    for suffix in ("-journal","-wal","-shm"):
        other=Path(str(path)+suffix)
        if os.path.lexists(other):
            safe(other)
    db=sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=5)
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        if init:
            db.execute("CREATE TABLE control(id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER, origin INTEGER, last INTEGER)")
            db.execute("INSERT INTO control VALUES(1,0,?,0)",(time.time_ns(),))
            db.execute("""CREATE TABLE snapshots(
                revision INTEGER PRIMARY KEY, fingerprint TEXT UNIQUE, observed TEXT,
                account TEXT, strategy TEXT, candidate TEXT, session TEXT, slot TEXT,
                draft TEXT UNIQUE, expires TEXT, preview TEXT,
                UNIQUE(account,strategy,candidate,session,slot,revision))""")
            db.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY, revision INTEGER, state TEXT, stamp TEXT)")
        yield db
        db.commit()
    finally:
        db.close()


def transition(db, planner, snapshot, now, revision, slot, strategy=STRATEGY):
    book, pre, quotes, decision, choice = snapshot
    if (strategy!=STRATEGY or book.get("account")!="fixture-A" or book.get("scope")!="synthetic/1"
            or type(revision) is not int or revision<1 or slot not in ("0730","1130","1630","2130")):
        return "BLOCKED",None
    paused, = db.execute("SELECT paused FROM control WHERE id=1").fetchone()
    if paused!=0:
        return "PAUSED",None
    clock=planner.evidence.timestamp
    digest=planner.evidence.digest
    key=digest([PIN,book,pre,quotes,choice,decision.observation])
    stamp=now.isoformat()
    observed=clock(book["at"])
    def record(rev,state):
        db.execute("INSERT INTO events(revision,state,stamp) VALUES(?,?,?)",(rev,state,stamp))
        return state,None

    old=db.execute("SELECT revision,fingerprint,observed,expires FROM snapshots ORDER BY revision DESC LIMIT 1").fetchone()
    if old:
        rev,prior,at,end=old
        state,when=db.execute("SELECT state,stamp FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        if now<clock(when) or revision<rev:
            return "STALE",None
        if state=="ISSUED" and now>=clock(end):
            record(rev,"EXPIRED")
            state="EXPIRED"
        if revision==rev:
            if key!=prior:
                return record(rev,"CONFLICT")
            return ("DUPLICATE" if state=="ISSUED" else state),None
        if revision!=rev+1 or observed<=clock(at):
            return "STALE",None
        if state=="ISSUED":
            record(rev,"SUPERSEDED")
    elif revision!=1:
        return "GAP",None
    draft=planner.select([snapshot],now)
    preview=expires=uid=None
    if draft and draft.ticker=="TEST" and planner.current(draft,snapshot,now):
        uid=draft.id
        expires=draft.expires
        preview=(draft.text()+"\nTEST • лот "+str(book["instruments"]["TEST"]["lot"])+
                 " шт. • срок по учебным часам\nЛокальный макет. Тест не отправлять. "+
                 "Реальную заявку пользователь вводит лично в Finam.")
    db.execute("INSERT INTO snapshots VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               (revision,key,book["at"],book["account"],strategy,"TEST",observed.date().isoformat(),
                slot,uid,expires,preview))
    status="ISSUED" if preview else "BLOCKED"
    record(revision,status)
    return status,preview


def command(args):
    if len(args)<3 or args[0]!="--test":
        return "BLOCKED",None
    root=Path(args[1])
    action=args[2]
    if action=="init":
        with journal(root,True):
            return "INITIALIZED",None
    if action=="pause":
        with journal(root) as db:
            if db.execute("UPDATE control SET paused=1 WHERE id=1 AND paused=0").rowcount:
                db.execute("""INSERT INTO events(revision,state,stamp)
                           SELECT max(revision),'REVOKED',CURRENT_TIMESTAMP FROM snapshots""")
            return "PAUSED",None
    if action not in ("start","plus","exit","partial","watch") or len(args)!=5:
        return "BLOCKED",None
    planner,demo=load()
    book=demo.sample(action)
    if action=="plus":
        # Second independent test observation one second after the base fixture.
        book["at"]=book["instruments"]["TEST"]["at"]=demo.stamp(4)
    snap=demo.fixture(book)
    with journal(root) as db:
        origin,last=db.execute("SELECT origin,last FROM control WHERE id=1").fetchone()
        wall=time.time_ns()
        if wall<max(origin,last):
            return "BLOCKED",None
        db.execute("UPDATE control SET last=? WHERE id=1",(wall,))
        now=demo.NOW+timedelta(microseconds=(wall-origin)//1000)
        if now < planner.evidence.timestamp(book["at"]):
            return "BLOCKED",None
        return transition(db,planner,snap,now,int(args[3]),args[4])


if __name__=="__main__":
    try:
        state,text=command(sys.argv[1:])
    except Exception:
        state,text="BLOCKED",None
    print(text or json.dumps(dict(status=state,submitted=False)))
    sys.exit(2 if state=="BLOCKED" else 0)
