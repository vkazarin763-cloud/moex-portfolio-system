"""Offline structural inspection only. No extraction, receipt creation or state."""
import argparse
from datetime import datetime,timezone
from decimal import Decimal
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import sys
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"artifact_privacy"))
import gate
from gate import check

PAPER="experimental-paper.json"
JOURNAL="experimental-trade-journal.json"
QUOTES="experimental-quotes.json"
ADVISORY="experimental-advisory-review.json"
RUN=52411783261
SHA="700f20e840947973f92ce026e219ec422f20db4bc25812d32f09d9ce616f94a7"
OBS="2026-12-28T23:53:52.923652+00:00"


def stamp(value):
    check(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)",value))
    return datetime.fromisoformat(value).astimezone(timezone.utc)


def price(value):
    check(type(value) in (str,int,float) and len(str(value))<=60)
    x=Decimal(str(value))
    check(x.is_finite() and 0<x<10**15)
    return x


def documents(path,pin):
    required=gate.REQUIRED-{ADVISORY} if pin==SHA else gate.REQUIRED
    check(path.absolute()==path.resolve(strict=True))
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        check(stat.S_ISREG(os.fstat(fd).st_mode))
        raw=stream.read(16_000_001)
    check(len(raw)<=16_000_000 and gate.digest(raw)==pin)
    # Bound the central directory before ZipFile constructs its member list.
    import struct
    sig,disk,first,count,total,size,offset,comment=struct.unpack("<4s4H2LH",raw[-22:])
    end=len(raw)-22
    if raw[-42:-38]==b"PK\x06\x07":
        _,volume,ptr,volumes=struct.unpack("<4sLQL",raw[-42:-22])
        check(volume==0 and volumes==1 and ptr==end-76)
        tag,length,_,_,d1,d2,n1,n2,sz,off=struct.unpack("<4sQ2H2L4Q",raw[ptr:ptr+56])
        check(tag==b"PK\x06\x06" and length==44 and d1==d2==0 and n1==n2==len(required))
        count,total,size,offset=n1,n2,sz,off
        end=ptr
    check(sig==b"PK\x05\x06" and disk==first==comment==0 and count==total==len(required)
          and size<=65536 and offset+size==end)
    docs={}
    with zipfile.ZipFile(BytesIO(raw)) as z:
        check(len(z.infolist())==total and set(z.namelist())==required)
        check(sum(i.file_size for i in z.infolist())<=48_000_000)
        for i in z.infolist():
            name=i.filename
            check(i.orig_filename==name and not i.flag_bits&1 and i.file_size<=gate.LIMIT
                  and stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG)
                  and i.compress_type in (0,8) and not i.external_attr&16)
            data=z.read(i)
            check(len(data)==i.file_size)
            if name=="state-sha.txt":
                check(re.fullmatch(rb"[0-9a-f]{40}",data.strip()))
                continue
            obj=gate.decode(data)
            check(isinstance(obj,(dict,list)))
            if name in (PAPER,JOURNAL,QUOTES):
                check(obj["research_only"] is True and obj["trading_enabled"] is False)
                docs[name]=obj
    return docs


def ledger(paper,journal,at):
    # Same signed replay invariant as gate.inspect and Swing import_cohort.
    # No private/1 wrapper or artificial source receipt for a historical ZIP.
    check(paper["status"]=="indicative_paper_pilot")
    b=paper["book"]
    check(stamp(b["last"])==stamp(paper["observed_at"])==at)
    check(stamp(journal.get("observed_at",paper["observed_at"]))==at)
    fills=b["fills"]
    check(isinstance(fills,list) and 41<=len(fills)<=5000)
    active={}
    seen=set()
    closed=iter(journal["closed_trades"])
    previous=None
    for n,f in enumerate(fills):
        key,t,q=f["id"],f["ticker"],f["qty"]
        check(isinstance(key,str) and key and key not in seen and re.fullmatch("[A-Z0-9]{1,12}",t))
        seen.add(key)
        check(type(q) is int and q and f["execution_allowed"] is False and f["indicative"] is True)
        when=stamp(f["at"])
        check(stamp(f["quote"])<=when<=at and (previous is None or previous<=when))
        previous=when
        price(f["price"])
        if t in active:
            entry=active.pop(t)
            check(n>=41 and f["action"]=="close" and q==-entry["qty"])
            row=next(closed)
            check(row["exit_id"]==key and row["entry_id"]==entry["id"] and row["ticker"]==t
                  and stamp(row["closed_at"])==when and price(row["exit_price"])==price(f["price"]))
            match(entry,row)
        else:
            check(f.get("action","open" if n<41 else None)=="open")
            check(f.get("direction",side(q))==side(q))
            active[t]=f
    check(isinstance(journal["closed_trades"],list))
    check(next(closed,False) is False and len(journal["closed_trades"])*2+len(active)==len(fills))
    check(set(active)==set(b["positions"]) and len(active)<=100)
    rows=journal["open_positions"]
    check(isinstance(rows,list) and len(active)==len(rows) and set(active)=={r["ticker"] for r in rows})
    for row in rows:
        t=row["ticker"]
        p=b["positions"][t]
        f=active[t]
        match(f,row)
        check(type(p["qty"]) is int and p["qty"]==f["qty"] and p["execution_allowed"] is False
              and p.get("ticker",t)==t and p.get("direction",row["direction"])==row["direction"]
              and price(p["avg"])==price(f["price"]) and stamp(p["mark_at"])<=at
              and price(p["mark"])==price(row["mark"])
              and stamp(p.get("opened_at",f["at"]))==stamp(f["at"]))
    return active


def side(q):
    return "LONG" if q>0 else "SHORT"


def match(f,row):
    check(type(row["qty"]) is int and row["qty"]==abs(f["qty"])
          and row["direction"]==side(f["qty"]) and stamp(row["opened_at"])==stamp(f["at"])
          and price(row["entry_price"])==price(f["price"]) and row.get("execution_allowed",False) is False)


def freshness(q,at):
    try:
        age=(at-stamp(q["timestamp"])).total_seconds()
        check(age>=0)
        if age>120:
            return "stale"
        bid,ask=price(q["bid"]),price(q["ask"])
        check(bid<=ask<=bid*Decimal("1.005"))
        return "within_120s"
    except (ValueError,TypeError,KeyError,ArithmeticError,OverflowError):
        return "unknown"


def inspect(path,pin,run,artifact,observed):
    at=stamp(observed)
    check(gate.PIN=="5ce4871ac0eb8e5f0dffe7f206351c0d8e28f9c7")
    check(run>0 and artifact>0 and at<=datetime.now(timezone.utc))
    if run==RUN or artifact==18096824664 or pin==SHA:
        check((run,artifact,pin,at)==(RUN,18096824664,SHA,stamp(OBS)))
    docs=documents(path,pin)
    active=ledger(docs[PAPER],docs[JOURNAL],at)
    if run==RUN:
        check(len(active)==41 and not docs[JOURNAL]["closed_trades"] and sum(f["qty"]<0 for f in active.values())==6)
    quotes=docs[QUOTES]["quotes"]
    check(isinstance(quotes,dict))
    ages=[freshness(quotes.get(t),at) for t in active]
    report=dict(schema="rc2-archive/1",status="historical_structure_only",open_count=len(active),
                closed_count=len(docs[JOURNAL]["closed_trades"]),historical_quotes={
                    k:ages.count(k) for k in ("within_120s","stale","unknown")},
                current_status="unknown",provider_verified=False,trade_enabled=False,
                entry_eligible=0,migration=False,blocked=["valuation","benchmark","borrow",
                "clearing","news","candles","external_receipt"])


    if run==RUN:
        check(ages.count("stale")==41)
        report.update(status="historical_partial", missing=[ADVISORY], draft=False)
        report["blocked"].append("missing_advisory_review")
    return report


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--zip",type=Path,required=True)
    p.add_argument("--sha256",required=True)
    p.add_argument("--run",type=int,required=True)
    p.add_argument("--artifact",type=int,required=True)
    p.add_argument("--observed",required=True)
    try:
        a=p.parse_args()
        result=inspect(a.zip,a.sha256,a.run,a.artifact,a.observed)
        print(json.dumps(result,sort_keys=True))
        return 0 if result["status"]=="historical_structure_only" else 3
    except Exception:
        print('{"schema":"rc2-archive/1","status":"blocked","trade_enabled":false}')
        raise SystemExit(2) from None


if __name__=="__main__":
    sys.exit(main())
