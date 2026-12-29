"""Fixed offline integration replay. No transport, receipt issuer or live mode."""
import argparse
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
import fcntl
import os
from pathlib import Path
import sqlite3
import sys
import time

from . import fixture as fx
from news_monitor import __main__ as news
from portfolio_engine.paper import experimental as engine, benchmark_sync as sync
from portfolio_engine.tests.run_financial_offline import offline

# Use the same local import layout as the standalone privacy CLIs.
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"artifact_privacy"))
import budget
import state
from gate import REQUIRED,PIN,canonical,check,decode,digest

PAPER="experimental-paper.json"
JOURNAL="experimental-trade-journal.json"


def capture(root,seq,provider,fixture):
    """Two mock slots per route. Only completed deterministic fixture reads can replay."""
    model,method,prompt,output=(("trade-api","GetNewsHistory",0,0) if provider=="finam"
                                else ("tiny","analysis",100,50))
    key=digest(canonical(["fixture/1",seq,provider]))
    with state.database(root,"ro") as db:
        prior=db.execute("SELECT outcome FROM attempts WHERE id=?",(key,)).fetchone()
        start=db.execute("SELECT min(start) FROM windows").fetchone()[0]
    if prior:
        check(prior==("ok",))
        return fixture()  # pure replay only, never retry a provider
    if start is None:
        start=int(time.time())
    check(start<=time.time()<start+86400)
    tokens=2*(prompt+output)
    route=dict(calls=2,tokens=tokens,billing="free_only")
    raw=canonical(dict(provider=provider,start=start,stop=start+86400,known=start,
                       metadata=digest(b"fixture only"),calls=2,tokens=tokens,
                       routes={model+":"+method:route}))
    try:
        budget.reserve(root,raw,digest(raw),provider,model,method,key,prompt,output)
    except ValueError as exc:
        if str(exc)=="budget":
            return None
        raise
    try:
        result=fixture()
    except Exception:
        budget.settle(root,key,"unknown")
        raise
    budget.settle(root,key,"ok",prompt+output)
    return result


def monitor(history,book):
    assets=[dict(ticker=k,symbol=k+"@MISX",role="LONG" if p["qty"]>0 else "SHORT")
            for k,p in sorted(book["positions"].items())]
    assets.append(dict(ticker="TEST",symbol="TEST@MISX",role="WATCH"))
    roles={a["symbol"]:a["role"] for a in assets}
    start=int(fx.START.timestamp())
    manifest=dict(schema="news-shadow/1",assets=assets,start=start,expires=start+3600)
    with closing(sqlite3.connect(":memory:")) as db:
        for batch in history:
            page=batch["page"]
            report=news.scan(db,manifest,news.digest(manifest),lambda *_:page,
                             batch["at"],2 if page else 0)
        projection=news.watch_packet(db,roles,"TEST@MISX")
    return report,projection


def benchmark(book,quotes,now,prior,stale):
    at=now.isoformat()
    stamp=(now-timedelta(seconds=121 if stale else 0)).isoformat()
    idx=dict(symbol="MCFTR",currency="RUB",source="MOEX",unit="points",
             kind="total_return",price=100,at=stamp,known_at=at)
    start=(fx.START+timedelta(minutes=1)).isoformat()
    key=sync.binding("demo",start,at,"exit","MCFTR",idx,quotes,
                     {t:p["qty"] for t,p in book["positions"].items()},
                     book["initial"],book["fills"][0]["id"],book["cash"],book["equity"])
    receipt=sync.Receipt("demo",start,key,"no_external_flows",
                         sync.fingerprint([prior["baseline"],prior["latest"]]) if prior else "")
    return sync.compare("MCFTR",idx,book,quotes,at,"exit",receipt,prior)


def snapshot(seq,parent,book,monitor_state,decisions,documents=None):
    at=book["last"]
    files={k:'{"synthetic_unsupported":true}' for k in REQUIRED}
    for name,obj in (documents or {}).items():
        check(name in REQUIRED)
        files[name]=canonical(obj).decode()
    files["state-sha.txt"]=fx.ENGINE
    files[PAPER]=canonical(fx.envelope(book=book,observed_at=at,decisions=decisions)).decode()
    rows=[dict(ticker=k,qty=abs(p["qty"]),direction="LONG" if p["qty"]>0 else "SHORT")
          for k,p in sorted(book["positions"].items())]
    files[JOURNAL]=canonical(fx.envelope(open_positions=rows,closed_trades=[])).decode()
    raw=canonical(dict(schema="private/1",pin=PIN,run=seq,attempt=1,seq=seq,parent=parent,files=files))
    aux=canonical(dict(monitor=dict(seq=seq,**monitor_state),cursors=dict(ocr=0,sync=0,alerts=0),
                       notifications={str(i):"baseline" for i in range(41)}))
    return raw,aux


def cycle(seq,prev,aux,quota):
    book=decode(decode(prev)["files"][PAPER].encode())["book"]
    now=fx.START+timedelta(minutes=seq-1)
    cutoff=int(now.timestamp())-4
    history=aux["monitor"]["history"]
    symbols=[t+"@MISX" for t in book["positions"]]+["TEST@MISX"]
    page=capture(quota,seq,"finam",lambda:fx.page(seq,cutoff,symbols))
    history=history+[dict(at=cutoff,page=page)]
    report,projection=monitor(history,book)
    marks=fx.instruments(book,now)
    q=fx.quotes(now)
    q["quotes"].update(marks)
    pre=fx.envelope(rows=[fx.gate()])
    decision=page and capture(quota,seq,"groq",lambda:fx.bind(book,pre,q,fx.OPEN,now))
    documents={"experimental-quotes.json":q, "experimental-preflight.json":pre,
               "experimental-paper-selection.json":fx.OPEN,"experimental-held-news.json":report}
    diagnostics=dict(budget="blocked",candidate="WATCH")
    if decision:
        review=decision.review
        if seq==3:
            review=replace(review,financial=())
            decision=replace(decision,review=review)
        documents.update({"portfolio-research-input.json":review.data,
                          "experimental-hypotheses.json":review.hypotheses,
                          "experimental-direction-reviews.json":review.direction})
        diagnostics["review_root"]=review.root
        diagnostics["financial_receipts"]=len(review.financial)
        packets=engine.packets(review.data,review.hypotheses,pre,review.direction,book,
                               cutoff=review.cutoff,root=review.root,financial=review.financial)
        candidate=next(p for p in packets if p["ticker"]=="TEST")
        diagnostics.update(budget="mock",before_news=candidate["entry_status"],
                           blockers=candidate.get("blockers",[]))
        if (projection["news_status"]=="event_watch" or report["shadow_blocked"]
                or report["live_coverage"]!="verified" or not candidate["open_candidate"]):
            # A veto invalidates the earlier reviewed snapshot. Never re-sign it.
            pre["rows"][0]["news"].update(coverage="unknown",pending=projection["pending_refs"])
            pre["rows"][0]["paper_research_allowed"]=False
            decision=None
    # Negative challenge: even a forced open selection must fail at the real cycle boundary.
    after,decisions=engine.cycle(book,pre,q,fx.OPEN,now,decision=decision)
    check(after["fills"]==book["fills"] and len(after["positions"])==41)
    check(decisions[0]["entry_status"]=="WATCH" and "positive_evidence_required" in decisions[0]["blockers"])
    comparison=benchmark(after,marks,now,aux["monitor"].get("comparison"),seq==3)
    documents["portfolio-quality.json"]=comparison
    return snapshot(seq,digest(prev),after,dict(history=history,projection=projection,
                    report=report,comparison=comparison,diagnostics=diagnostics),decisions,documents)


def run(root,step,hook=None):
    """One fixed step. State pins are synthetic golden outputs, not external authority."""
    check(type(step) is int and 1<=step<=3)
    root=Path(root).absolute()
    check(root.resolve()==root)
    root.mkdir(mode=0o700,exist_ok=True)
    state.safe(root,True)
    pins=decode(Path(__file__).with_name("demo_heads.json").read_bytes())
    store,quota=root/"demo-state",root/"demo-quota"
    fd=os.open(root,os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not os.listdir(fd):
            check(step==1)
            state.initialize(store)
            budget.initialize(quota)
            raw,aux=snapshot(1,state.ZERO,fx.seed(),dict(history=[]),[])
            state.commit(store,canonical(pins[0]),raw,aux,fx.START.timestamp())
        check(set(os.listdir(fd))=={store.name,quota.name})

        with state.database(store,"ro") as db:
            seq=db.execute("SELECT max(seq) FROM revisions").fetchone()[0]
        check(seq in (step,step+1))
        with state.database(quota,"ro") as db:
            for i in range(2,min(seq,3)+1):
                for provider in ("finam","groq"):
                    key=digest(canonical(["fixture/1",i,provider]))
                    check(db.execute("SELECT outcome FROM attempts WHERE id=?",(key,)).fetchone()==("ok",))
        trust=canonical(pins[step])
        t=fx.START.timestamp()+step*60
        if seq==step:
            prior=canonical(pins[step-1])
            prev,meta,_=state.restore(store,prior,t)
            raw,aux=cycle(step+1,prev,meta,quota)
            state.commit(store,trust,raw,aux,t,previous_trust=prior,hook=hook)
        _,_,public=state.restore(store,trust,t)
        return public
    finally:
        os.close(fd)


if __name__=="__main__":
    sys.addaudithook(offline)
    parser=argparse.ArgumentParser()
    parser.add_argument("--demo-step",type=int,choices=(1,2,3),required=True)
    parser.add_argument("--private",type=Path,required=True)
    args=parser.parse_args()
    try:
        print(canonical(run(args.private,args.demo_step)).decode())
    except Exception:
        print('{"schema":"paper-aggregate/1","status":"blocked"}')
        raise SystemExit(2) from None
