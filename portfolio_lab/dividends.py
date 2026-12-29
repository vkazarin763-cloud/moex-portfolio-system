"""Isolated cash-dividend shadow ledger. Only synthetic histories are supported."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3

from .book import START, fee
from .private import workspace
from .sessions import digest, MSK

SCHEMA = "dividend-shadow/1"
# Document bytes are evidence for terms only. All clocks and identities below are fixtures.
TERMS = {
    "FIXR": (10, 28, "https://media.fix-price.com/news/pao-fiks-prays-obyavlyaet-rezultaty-golosovaniya-na-vosa11/?back=13647",
             "84dfa5c88c846d85cb4803b824bb77d0cfb747c2e700873d353582c5cc2ef4f4"),
    "OZPH": (51, 29, "https://ozonpharm.ru/wp-content/uploads/2026/12/otchet-itogi-golosovaniya231226.pdf",
             "f6ff0d600bb3c468919a8458364c2307aa802babd7ed8af3cd59753dcc4e5be6"),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def time_at(day, hour=18):
    return datetime(2026,12,day,hour,tzinfo=MSK).isoformat()


def stamp(value):
    require(isinstance(value,str),"timestamp")
    t = datetime.fromisoformat(value)
    require(t.tzinfo is not None and t.isoformat()==value,"timestamp")
    return t.astimezone(MSK)


def integer(n, minimum=0):
    require(type(n) is int and minimum<=n<=10**12,"integer_range")
    return n


# Synthetic continuous history from a flat book. Additional sessions map to
# the NEXT trading day. The final day is a settlement boundary only.
CALENDAR = {23:None,24:24,25:25,26:28,27:28,28:28,29:29,30:30,31:None}
SETTLE = {24:25,25:28,28:29,29:30,30:31}


def fixture(symbol, qty):
    amount,day,url,sha = TERMS[symbol]
    cutoff = next(k for k,v in SETTLE.items() if v==day)
    identity = ["TEST-"+symbol,"SYNTH","RUB"]
    event = dict(id=symbol+"-2026-9M",ticker=symbol,identity=identity,kind="cash",
                 revision=1,decision="approved",source=url,sha256=sha,kop=amount,
                 published=time_at(23,9),known_at=time_at(23,10),
                 cutoff=time_at(cutoff),record=time_at(day,20))
    return dict(schema=SCHEMA,synthetic=True,event=event,at=time_at(day,21),
                calendar=[[k,v] for k,v in CALENDAR.items()],history="complete_flat_24",
                fill_count=1,fills=[fill(1,24,qty,symbol)],policy="synthetic_long13_short100",
                mark=dict(identity=identity.copy(),at=time_at(day,21),basis="raw_ex",
                          bid=990,ask=992),payments=[])


def fill(seq,day,qty,symbol="FIXR"):
    trading = CALENDAR[day]
    return dict(seq=seq,identity=["TEST-"+symbol,"SYNTH","RUB"],at=time_at(day,12),trading=trading,
                settles=time_at(SETTLE[trading],17),
                settled_at=time_at(SETTLE[trading],17),qty=qty,price=1000,fee=10)


def entitlement(settled,amount,e,record,now,payments):
    gross=settled*amount
    tax=fee(max(gross,0),1300)
    net=gross-tax
    paid=0
    seen=set()
    previous=record
    for p in payments:
        require(set(p)=={"confirmed","id","event","currency","at","known_at","signed_kop"},
                "payment_schema")
        require(p["confirmed"] is True and p["event"]==e["id"] and p["currency"]=="RUB",
                "payment_proof")
        require(isinstance(p["id"],str) and 0<len(p["id"])<=64 and p["id"] not in seen,"payment_id")
        seen.add(p["id"])
        when=stamp(p["at"])
        require(previous<=when<=stamp(p["known_at"])<=now,"payment_clock")
        previous=when
        v=integer(p["signed_kop"],-10**12)
        require(v*net>0 and abs(paid+v)<=abs(net),"payment_amount")
        paid+=v
    pending=net-paid
    return gross,tax,net,paid,pending


def evaluate(x):
    require(set(x)=={"schema","synthetic","event","at","calendar","history","fill_count",
                     "fills","policy","mark","payments"},"snapshot_schema")
    require(x["schema"]==SCHEMA and x["synthetic"] is True,"synthetic_only")
    e=x["event"]
    require(set(e)=={"id","ticker","identity","kind","revision","decision","source",
                     "sha256","kop","published","known_at","cutoff","record"},"event_schema")
    now=stamp(x["at"])
    require(e["kind"]=="cash","unsupported")
    require(e["decision"]=="approved","unapproved")
    require(e["ticker"] in TERMS,"unknown_security")
    amount,day,url,sha=TERMS[e["ticker"]]
    identity=["TEST-"+e["ticker"],"SYNTH","RUB"]
    require(e["identity"]==identity and e["id"]==e["ticker"]+"-2026-9M","identity")
    require(e["source"]==url and e["sha256"]==sha and integer(e["kop"],1)==amount,"source")
    integer(e["revision"],1)
    require(digest(x["calendar"])==digest(list(CALENDAR.items())),"calendar")
    cutoff=stamp(e["cutoff"])
    record=stamp(e["record"])
    require(record==stamp(time_at(day,20)) and cutoff==stamp(time_at(cutoff.day))
            and SETTLE.get(cutoff.day)==day,"record")
    require(stamp(e["published"])<=stamp(e["known_at"])<=min(now,cutoff),"late_or_future")
    require(record<=now<=stamp(time_at(31,23)),"outside_coverage")
    require(x["history"]=="complete_flat_24" and isinstance(x["fills"],list),"history")
    require(integer(x["fill_count"])==len(x["fills"]),"incomplete_history")
    require(isinstance(x["payments"],list),"payments")
    require(x["policy"]=="synthetic_long13_short100","unknown_tax_or_compensation")
    q=x["mark"]
    require(set(q)=={"identity","at","basis","bid","ask"},"mark_schema")
    require(q["identity"]==identity and q["basis"]=="raw_ex" and stamp(q["at"])==now,"mark")
    bid,ask=integer(q["bid"],1),integer(q["ask"],1)
    require(bid<=ask,"crossed")
    cash,held,settled,fees=START,0,0,0
    last=stamp(time_at(24,0))
    for seq,f in enumerate(x["fills"],1):
        require(set(f)-{"settled_at"}=={"seq","identity","at","trading","settles","qty","price","fee"},
                "fill_schema")
        require(f["identity"]==identity,"fill_identity")
        at=stamp(f["at"])
        trade=CALENDAR.get(at.day)
        require(integer(f["seq"],1)==seq and last<=at<=now and trade in SETTLE
                and 10<=at.hour<18 and integer(f["trading"])==trade,"fill_history")
        last=at
        due=stamp(f["settles"])
        require(due==stamp(time_at(SETTLE[trade],17)),"settlement")
        n=integer(f["qty"],-10**9)
        require(n!=0 and abs(n)<=10**9,"quantity")
        require("settled_at" not in f or (due<=now and f["settled_at"]==f["settles"]),
                "future_or_invalid_settlement")
        held+=n
        if due<=record:
            require(f.get("settled_at")==f["settles"],"settlement_unknown")
            settled+=n
        fees+=integer(f["fee"])
        cash-=n*integer(f["price"],1)+f["fee"]
    gross,tax,net,paid,pending=entitlement(settled,amount,e,record,now,x["payments"])
    cash+=paid
    mark=held*(bid if held>=0 else ask)
    reserve=max(-pending,0)
    result=dict(gross=gross,tax=tax,scenario_net=net,paid=paid,fees=fees,
                receivable=max(pending,0),payable=reserve,cash=cash,
                equity=cash+mark+pending,dividend_adjusted_cash=cash-reserve,
                settled=settled,held=held)
    for v in result.values():
        require(abs(v)<2**63,"overflow")
    return result


def append(db,x):
    """Single synthetic instrument stream per action. Each snapshot carries full history."""
    raw=json.dumps(x,sort_keys=True,allow_nan=False)
    require(len(raw)<1000000,"size")
    result=evaluate(x)
    key=x["event"]["id"]
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA application_id").fetchone()[0]!=60102:
            require(not db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0],"foreign_db")
            db.execute("PRAGMA application_id=60102")
            db.execute("CREATE TABLE events(id TEXT, seq INTEGER, payload TEXT, chain TEXT, PRIMARY KEY(id,seq))")
        chain=SCHEMA
        old=None
        duplicate=False
        count=0
        for seq,payload,stored in db.execute("SELECT seq,payload,chain FROM events WHERE id=? ORDER BY seq",(key,)):
            count+=1
            chain=digest([chain,payload])
            require(seq==count and stored==chain,"history_conflict")
            duplicate |= payload==raw
            old=json.loads(payload)
        if duplicate:
            return result,True
        if old:
            require(stamp(x["at"])>stamp(old["at"]),"stale_or_conflict")
            require(digest(x["event"])==digest(old["event"]),"revision_review")
            for name in ("fills","payments"):
                prior=old[name]
                require(digest(x[name][:len(prior)])==digest(prior),"rewritten_history")
                for row in x[name][len(prior):]:
                    require(stamp(row["known_at"] if name=="payments" else row["at"])>stamp(old["at"]),"retroactive")
        db.execute("INSERT INTO events VALUES (?,?,?,?)",(key,count+1,raw,digest([chain,raw])))
    return result,False


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--private",type=Path,required=True)
    parser.add_argument("--demo",action="store_true",required=True)
    args=parser.parse_args()
    os.umask(0o077)
    with workspace(args.private) as root, closing(sqlite3.connect(root/"dividend-v1.sqlite")) as db:
        rows=[append(db,fixture(k,n)) for k,n in (("FIXR",1000),("OZPH",10))]
    print(json.dumps(dict(schema=SCHEMA,synthetic_only=True,trade_enabled=False,
                          real_status="WATCH",real_entitlement=None,
                          duplicate=all(d for _,d in rows),
                          scenario_receivable_kop=sum(r["receivable"] for r,_ in rows),
                          scenario_paid_kop=sum(r["paid"] for r,_ in rows))))


if __name__=="__main__":
    main()
