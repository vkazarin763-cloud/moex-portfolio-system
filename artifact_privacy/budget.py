"""Private, single-host request accounting. No transport or automatic retries."""
from pathlib import Path
import re
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import state
from gate import canonical, check, decode, digest

DDL = """
BEGIN IMMEDIATE;
CREATE TABLE clock(last INTEGER NOT NULL);
INSERT INTO clock VALUES(0);
CREATE TABLE windows(provider TEXT, start INTEGER, stop INTEGER, pin TEXT UNIQUE,
                     PRIMARY KEY(provider,start));
CREATE TABLE attempts(id TEXT PRIMARY KEY, pin TEXT, route TEXT, stamp INTEGER,
                      reserved INTEGER, charged INTEGER, outcome TEXT, actual INTEGER);
CREATE INDEX pool ON attempts(pin,route);
CREATE INDEX rolling ON attempts(stamp);
COMMIT;
"""
METHODS = {"groq":{"analysis","review","fallback"},
           "gigachat":{"fallback"},
           "finam":{"GetAccount","GetOrders","Trades","GetAssetParams","Auth","Usage","Clock","GetAsset","Schedule","LastQuote","GetNewsHistory"}}


def integer(x, low=0):
    check(type(x) is int and low <= x <= 10**10)
    return x


def initialize(root):
    # Separate directory, never roll counters back with a book backup.
    with state.database(root,"create") as db:
        db.executescript(DDL)


def policy(config, trusted_pin):
    c=decode(config)
    check(set(c)==set("provider start stop known calls tokens routes metadata".split()))
    check(digest(canonical(c))==trusted_pin and re.fullmatch("[a-f0-9]{64}",c["metadata"]))
    provider=c["provider"]
    check(provider in METHODS and integer(c["start"]) <= integer(c["known"]) < integer(c["stop"]))
    check(c["stop"]-c["start"] <= 86400)
    integer(c["calls"],1)
    integer(c["tokens"])
    check(type(c["routes"]) is dict and c["routes"])
    for key,r in c["routes"].items():
        model,method=key.split(":")
        check(re.fullmatch("[a-z0-9./_-]{1,80}",model) and method in METHODS[provider])
        check((provider=="finam") == (model=="trade-api"))
        check(set(r)=={"calls","tokens","billing"} and r["billing"]=="free_only")
        integer(r["calls"],1)
        integer(r["tokens"])
    return c


def fits(db,c,trusted_pin,route,cost,now,attempts=1):
    """Capacity only. Never grants permission without a committed reserve."""
    limits=c["routes"][route]
    provider=c["provider"]
    for rule,where,args in ((c,"pin=?",(trusted_pin,)),
                            (limits,"pin=? AND route=?",(trusted_pin,route)),
                            ({"calls":60,"tokens":150000},"stamp>? AND reserved>0",(now-86400,))):
        if provider=="finam" and rule not in (c,limits):
            continue
        calls,tokens=db.execute("SELECT count(*),coalesce(sum(charged),0) FROM attempts WHERE "+where,args).fetchone()
        if calls+attempts>rule["calls"] or tokens+cost>rule["tokens"]:
            return False
    return True


def reserve(root, config, trusted_pin, provider, model, method, attempt, prompt, max_output):
    """Return once for a new committed slot. Any failure means do not send."""
    c=policy(config,trusted_pin)
    check(provider==c["provider"] and ":" not in model and ":" not in method)
    route=model+":"+method
    limits=c["routes"][route]
    check(re.fullmatch("[a-f0-9]{64}",attempt))
    cost=integer(prompt)+integer(max_output)
    if provider=="finam":
        check(cost==0)
    else:
        check(prompt>0 and max_output>0)
    with state.database(root,"rw") as db:
        db.execute("BEGIN IMMEDIATE")
        now=int(time.time())
        last,=db.execute("SELECT last FROM clock").fetchone()
        check(now>=last)
        db.execute("UPDATE clock SET last=?",(now,))
        if not c["known"]<=now<c["stop"]:
            db.execute("COMMIT")
            raise ValueError("window")
        old=db.execute("SELECT stop,pin FROM windows WHERE provider=? ORDER BY start DESC LIMIT 1",
                       (provider,)).fetchone()
        if not old or old[1]!=trusted_pin:
            check(not old or c["start"]>=old[0])
            db.execute("INSERT INTO windows VALUES(?,?,?,?)",(provider,c["start"],c["stop"],trusted_pin))
        check(not db.execute("SELECT 1 FROM attempts WHERE pin=? AND outcome IN ('429','overrun')",
                             (trusted_pin,)).fetchone())
        check(not db.execute("SELECT 1 FROM attempts WHERE id=?",(attempt,)).fetchone())
        if not fits(db,c,trusted_pin,route,cost,now):
            db.execute("COMMIT")
            raise ValueError("budget")
        db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,NULL,NULL)",
                   (attempt,trusted_pin,route,now,cost,cost))
        db.execute("COMMIT")
    return attempt


def settle(root, attempt, outcome, actual=None):
    """No refunds. Even failed, interrupted and unreported attempts retain their ceiling."""
    check(outcome in ("ok","failed","timeout","unknown","429"))
    if actual is not None:
        integer(actual)
    with state.database(root,"rw") as db:
        db.execute("BEGIN IMMEDIATE")
        reserved,prior,used=db.execute("SELECT reserved,outcome,actual FROM attempts WHERE id=?",
                                       (attempt,)).fetchone()
        charge=max(reserved,actual or 0)
        if charge>reserved and outcome!="429":
            outcome="overrun"
        if prior is not None:
            check((prior,used)==(outcome,actual))
            return
        db.execute("UPDATE attempts SET charged=?,outcome=?,actual=? WHERE id=?",
                   (charge,outcome,actual,attempt))
        db.execute("COMMIT")


def main():
    try:
        op,root=sys.argv[1:]
        if op=="init":
            initialize(root)
        elif op=="reserve":
            pin=state.read_fd(3,64).decode("ascii")
            config=state.read_fd(4,16384)
            request=decode(state.read_fd(0,2048))
            reserve(root,config,pin,**request)
        elif op=="settle":
            settle(root,**decode(state.read_fd(0,2048)))
        else:
            raise ValueError
        print("committed")
        return 0
    except Exception:
        print("blocked")
        return 2


if __name__=="__main__":
    sys.exit(main())
