"""Synthetic producer. Only tests can mint their own receipts."""
from copy import deepcopy
from .financial_fixture import financial, receipt
from datetime import timedelta
from portfolio_engine.paper import entry_evidence as e, experimental as engine


def bind(book, preflight, quotes, choice, now):
    def at(seconds):
        return (now-timedelta(seconds=seconds)).isoformat()

    def doc():
        return dict(research_only=True,trading_enabled=False,rows=[])

    data, hypotheses, direction = doc(),doc(),doc()
    for d in (data,hypotheses,preflight,direction,quotes):
        d.update(schema=e.VERSION,base=e.BASE)
    proofs=[]
    for serial,g in enumerate(preflight["rows"],1):
        t, key, side = g["ticker"], g["issuer_key"], g["hypothesis"]
        symbol = t+"@MISX"
        isin = f"RU{serial:010d}"
        lot = int(g["trade_lot_size"])
        g.update(blocked=[], instrument=dict(symbol=symbol, isin=isin, board="TQBR",currency="RUB",
            lot=lot,level=1,eligibility="nonqual_permitted",trading="open",permission=side,
            broker_at=at(12),listing_at=at(13),broker_source="a"*64,listing_source="b"*64),
            news=dict(symbol=symbol,start=at(260000),end=at(20),known_at=at(17),
                      coverage="complete",pending=[],source="c"*64))
        if side=="SHORT_RESEARCH":
            g["loan"]=dict(isin=isin,shares=lot,known_at=at(10),expires=at(-100000),apr="0.13",
                basis="ACT/365",risk_rate="1",margin_per_share_rub="50",dividends="clear",source="d"*64)
        pair=dict(ticker=t,issuer_key=key,hypothesis=side)
        h=dict(pair,news_status="reviewed_clear",analyst_present=True)
        f=financial(t,key,isin,now)
        proofs.append(receipt(f,now-timedelta(seconds=60)))
        m=dict(ticker=t,isin=isin,period=f["period"],as_of=f["as_of"],published_at=at(200),
               known_at=at(100),source=f["content_sha256"],metrics={"net_income":200,"fcf":400},reasons=[])
        src=dict(issuer_key=key,financial=f,preliminary_metrics=m,analyst=dict(provider="groq",known_at=at(50),
            subject=e.digest([e.VERSION,m,h]),source="f"*64,verdict="supported"))
        data["rows"].append(src)
        hypotheses["rows"].append(h)
        direction["rows"].append(dict(pair,verdict="conditional_only",status="completed",
            provider="gigachat",known_at=at(6),subject=e.digest([e.VERSION,src,h,g]),source="1"*64))
        q=quotes["quotes"].get(t)
        if q:
            q.update(bid_at=q["timestamp"],ask_at=q["timestamp"],received_at=at(0),bid_shares=lot,
                     ask_shares=lot,isin=isin,symbol=symbol,board="TQBR",session="open")
    cutoff=now-timedelta(seconds=4)
    root=e.snapshot(data,hypotheses,preflight,direction,book,cutoff)
    r=e.Review(data,hypotheses,direction,cutoff,root,tuple(proofs))
    decided=now-timedelta(seconds=2)
    intent=e.digest([root,decided.isoformat(),choice])
    return e.Decision(r,decided,intent,e.digest([intent,quotes]))


def cycle(book,preflight,quotes,choice,now):
    preflight,quotes=deepcopy((preflight,quotes))
    decision=bind(book,preflight,quotes,choice,now) if choice["open"] else None
    return engine.cycle(book,preflight,quotes,choice,now,decision=decision)
