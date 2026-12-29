"""Lab/6 fixed synthetic T+1 scenario. No external instruments or live calendar."""
from .dividends import entitlement, require, stamp
from .sessions import digest

MODELS = ("control","adaptive","defensive")
# Observation day -> trading day; trading day -> settlement timestamp (UTC).
TRADE = {"2026-12-20":"2026-12-21","2026-12-21":"2026-12-21",
         "2026-12-22":"2026-12-22"}
DUE = {"2026-12-21":"2026-12-22T11:00:00+00:00",
       "2026-12-22":"2026-12-23T11:00:00+00:00"}
RECORD = "2026-12-22T12:00:00+00:00"
UNITS = ["shares","RUB/kopeck","annual_fraction","bps"]
SYMBOLS = ("GAZP","AFKS")


def terms(row):
    return digest([row["loan"],row["borrow_apr"],row["borrow_qty"],row["shortable"]])


def check(s,state,now):
    x=s["corporate"]
    v=s["control_inputs"]["verified"]
    rows=v["rows"]
    require(v["dividends"]==[] and x["policy"]=="synthetic_long13_short100","legacy")
    require(x["trade"]==TRADE and x["due"]==DUE and now.date().isoformat() in TRADE,"calendar")
    require(s["calendar"]==dict(source="fixture",days={
        d:[d+"T11:00:00Z",d+"T13:00:00Z"] for d in TRADE}),"coverage")
    require(all(a["quote"]["basis"]=="raw" for a in s["assets"].values()),"adjusted")
    ids={k:r["isin"] for k,r in rows.items()}
    require(ids==state.get("ids",ids) and len(set(ids.values()))==len(ids),"identity")
    for k,r in rows.items():
        if "loan" in r:
            require(r["loan"]["units"]==UNITS and r["recall"] is False,"terms")

    events=x["events"]
    require(set(events)==set(SYMBOLS) and set(x["books"])==set(MODELS),"scope")
    for k,e in events.items():
        require(e==dict(id=k+"-fixture-1",isin=ids[k],record=RECORD,revision=1,
                        approved=True,kop=100,known="2026-12-20T11:00:00+00:00")
                and digest(e)==digest(dict(e,revision=1,approved=True,kop=100))
                and stamp(e["known"])<=now,"revision")
    return {m:balance(m,state,x,now) for m in MODELS}


def balance(model,state,x,now):
    old=state.get(model,[])
    ledger=old[5] if old else {}
    history=ledger.get("deliveries",[])
    book=x["books"][model]
    due=[f for f in history if stamp(f["due"])<=now]
    require(book["settled"]==[digest(f) for f in due],"settlement_unknown")
    record=stamp(RECORD)
    pay=book["payments"]
    require(set(pay)==set(SYMBOLS),"payment_scope")
    total=receivable=liability=0
    seen=set()
    for k,e in x["events"].items():
        prior=ledger.get("payments",{}).get(k,[])
        rows=pay[k]
        require(isinstance(rows,list) and digest(rows[:len(prior)])==digest(prior),"correction")
        for p in rows:
            require(p["id"] not in seen,"duplicate_payment")
            seen.add(p["id"])
        if state.get("signed_at"):
            require(all(stamp(p["known_at"])>stamp(state["signed_at"]) for p in rows[len(prior):]),"late")
        if now<record:
            require(not rows,"early")
            continue
        n=sum(f["shares"] for f in due if f["ticker"]==k and stamp(f["due"])<=record)
        _,_,_,paid,pending=entitlement(n,e["kop"],e,record,now,rows)
        total+=paid
        receivable+=max(0,pending)
        liability+=min(0,pending)
    return total,receivable,liability,pay


def record_fills(ledger,model,now,fills):
    for k,f in fills.items():
        if f["shares"]:
            ledger.setdefault("deliveries",[]).append(dict(model=model,ticker=k,
                at=now.isoformat(),shares=f["shares"],due=DUE[TRADE[now.date().isoformat()]]))
