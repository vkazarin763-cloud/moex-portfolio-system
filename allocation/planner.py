"""Offline draft calculator. All money in integer kopecks, all quantities in shares."""
from dataclasses import dataclass, asdict
from datetime import timedelta
from decimal import Decimal
from portfolio_engine.paper import entry_evidence as evidence
from portfolio_engine.execution.guardrails import (OrderIntent, ExecutionConfig,
    validate_intent, deterministic_intent_id)


def require(ok):
    if not ok:
        raise ValueError("blocked")


def num(n, low=0, high=10**12):
    require(type(n) is int and low<=n<=high)
    return n


def up(amount,bps):
    return (amount*bps+9999)//10000


def rub(k):
    return f"{Decimal(k)/100:.2f}"


@dataclass(frozen=True)
class Policy:
    reserve: int=2000
    issuer: int=2000
    sector: int=4000
    turnover: int=3000
    min_gain: int=3000
    spread: int=30
    slip_ticks: int=1


@dataclass(frozen=True)
class Draft:
    id: str
    ticker: str
    name: str
    side: str
    lots: int
    shares: int
    limit: int
    gross: int
    commission: int
    excess: int | None
    reason: str
    issued: str
    expires: str

    def text(self):
        return (f"ПРОЕКТ ЗАЯВКИ — НЕ ОТПРАВЛЕНА\nСИНТЕТИЧЕСКИЙ ПРИМЕР\n"
                f"{self.ticker} — {self.name} | {self.side}\n"
                f"Лотов {self.lots}, штук {self.shares}, лимит {rub(self.limit)} ₽\n"
                f"Сумма {rub(self.gross)} ₽, комиссия {rub(self.commission)} ₽\n"
                f"{self.reason}\nСоздан {self.issued}, до {self.expires} исключительно\nID {self.id}")


def fee(a,side,value):
    return up(value,num(a[side],0,1000))+up(value,num(a["exchange"],1,1000))


def reconcile(a,now):
    require(a["scope"]=="synthetic/1" and a["account"]=="fixture-A" and
            a["currency"]=="RUB" and a["cash_basis"]=="own_settled_net_of_orders"
            and a["complete"] is True and a["margin"] is False and a["origin"]=="flat")
    at=evidence.timestamp(a["at"])
    require(at<=now<at+timedelta(seconds=30))
    instruments=a["instruments"]
    actual={k:0 for k in instruments}
    free_to_sell=actual.copy()
    pending=actual.copy()
    balance=flows=turnover=blocked=0
    seen=set()
    def unique(row):
        key=row["id"]
        require(isinstance(key,str) and key and key not in seen and
                row["account"]==a["account"] and evidence.timestamp(row["at"])<=at)
        seen.add(key)

    for f in a["flows"]:
        unique(f)
        require(f["settled"] is True)
        flows+=num(f["amount"],-10**12)
    balance=flows
    orders={}
    for o in a["orders"]:
        unique(o)
        require(o["side"] in ("BUY","SELL") and o["ticker"] in instruments)
        lot=num(instruments[o["ticker"]]["lot"],1)
        require(num(o["shares"],1)%lot==0 and num(o["limit"],1)%num(instruments[o["ticker"]]["tick"],1)==0)
        orders[o["id"]]=[o,0]
    last=None
    for f in a["fills"]:
        unique(f)
        o,done=orders[f["order"]]
        k=o["ticker"]
        when=evidence.timestamp(f["at"])
        require((last is None or last<=when) and evidence.timestamp(o["at"])<=when)
        last=when
        n=num(f["shares"],1)
        price=num(f["price"],1)
        buy=o["side"]=="BUY"
        require(n%instruments[k]["lot"]==0 and price%instruments[k]["tick"]==0
                and (price<=o["limit"] if buy else price>=o["limit"]))
        orders[o["id"]][1]+=n
        actual[k]+=n if buy else -n
        require(actual[k]>=0 and type(f["settled"]) is bool)
        turnover+=price*n
        balance-=num(f["fee"])
        if buy:
            balance-=price*n
            if f["settled"]:
                free_to_sell[k]+=n
        else:
            free_to_sell[k]-=n
            require(free_to_sell[k]>=0)
            if f["settled"]:
                balance+=price*n
    projected=actual.copy()
    busy=set()
    for o,done in orders.values():
        left=o["shares"]-done
        require(done==num(o["filled"]) and left>=0)
        if left==0:
            require(o["status"]=="filled")
        elif o["status"]!="cancelled":
            require(o["status"]==("partial" if done else "active"))
            k=o["ticker"]
            busy.add(k)
            turnover+=left*o["limit"]
            if o["side"]=="BUY":
                projected[k]+=left
                value=left*o["limit"]
                pending[k]+=left*max(o["limit"],num(instruments[k]["bid"],1))
                blocked+=value+fee(a,"BUY",value)
            else:
                projected[k]-=left
                free_to_sell[k]-=left
                require(free_to_sell[k]>=0)
    require(balance==num(a["cash"]) and balance-blocked==num(a["available"]))
    for key,expected in (("actual",actual),("projected",projected),("sellable",free_to_sell)):
        require({k:num(v) for k,v in a[key].items()}==expected)
    gross={}
    for k,r in instruments.items():
        require(r["type"]=="equity" and r["at"]==a["at"])
        require(all(type(r[x]) is str and r[x].strip() and r[x].isprintable()
                    for x in ("issuer","sector","isin","name")))
        tick=num(r["tick"],1)
        num(r["lot"],1)
        require(0<num(r["bid"])<num(r["ask"]) and r["bid"]%tick==r["ask"]%tick==0)
        gross[k]=actual[k]*num(r["bid"],1)+pending[k]
    nav=balance+sum(gross.values())-sum(pending.values())
    # Unsettled sale proceeds are receivables, never available money.
    nav+=sum(f["price"]*f["shares"] for f in a["fills"]
             if not f["settled"] and orders[f["order"]][0]["side"]=="SELL")
    require(nav==num(a["nav"],1))
    return dict(nav=nav,pnl=nav-flows,flows=flows,turnover=turnover,
                gross=gross,busy=busy,free=balance-blocked)


def calculate(a,pre,q,decision,choice,now,policy):
    b=reconcile(a,now)
    for v in (policy.reserve,policy.issuer,policy.sector,policy.turnover,policy.spread):
        num(v,1,10000)
    num(policy.min_gain,1)
    num(policy.slip_ticks,1,10)
    require(a["news"]=="clear" and a["session"]=="open")
    selected=choice["open"]+choice["close"]
    require(len(selected)==1)
    k=selected[0]["ticker"]
    g=evidence.index(pre,"ticker")[k]
    r=a["instruments"][k]
    require(evidence.timestamp(a["at"])<=decision.review.cutoff)
    allowed=evidence.authorize(decision,a,pre,q,choice,now)
    require(g["hypothesis"]=="LONG_RESEARCH" and allowed.get(k)==r["sector"]
            and g["issuer_key"]==r["issuer"] and g["instrument"]["isin"]==r["isin"]
            and k not in b["busy"])
    lot,tick=num(r["lot"],1),num(r["tick"],1)
    require(g["instrument"]["lot"]==lot)
    quote=q["quotes"][k]
    bid,ask=r["bid"],num(r["ask"],1)
    require(Decimal(quote["bid"])*100==bid and Decimal(quote["ask"])*100==ask
            and bid%tick==ask%tick==0 and 0<ask-bid and (ask-bid)*10000<=bid*policy.spread)
    slip=tick*policy.slip_ticks
    require(bid>slip)
    buy=a["review"]=="enter"
    require(buy or a["review"]=="thesis_invalidated")
    require([x["ticker"] for x in choice["open" if buy else "close"]]==[k] and choice["close" if buy else "open"]==[])
    side="BUY" if buy else "SELL"
    limit=ask+slip if buy else bid-slip
    depth=min(quote["bid_shares"],quote["ask_shares"])
    n=min(depth,1000000//limit)  # Existing 10,000 RUB per draft ceiling
    if buy:
        require(not a["actual"][k] and a["horizon_days"]==365)
        proof,=[p for p in decision.review.financial if p.ticker==k]
        scenario=a["scenario"]
        require(proof.scenario==evidence.digest(scenario)
                and scenario["isin"]==r["isin"] and scenario["unit"]=="kop/share"
                and scenario["days"]==365 and evidence.timestamp(scenario["at"])==evidence.timestamp(proof.reviewed_at))
        target=num(scenario["exit_bid"],1)-slip
        require(target>limit)
        for field,cap in (("issuer",policy.issuer),("sector",policy.sector)):
            used=sum(v for t,v in b["gross"].items() if a["instruments"][t][field]==r[field])
            n=min(n,(b["nav"]*cap//10000-used)//limit)
        n=min(n,(b["nav"]*policy.turnover//10000-b["turnover"])//limit)
        cash=b["free"]-up(b["nav"],policy.reserve)
        n=min(n,cash//limit)
    else:
        n=min(n,a["sellable"][k])
    n=n//lot*lot
    if buy:
        while n>0 and n*limit+fee(a,side,n*limit)>cash:
            n-=lot
    require(n>0)
    gross=n*limit
    commission=fee(a,side,gross)
    require(commission<gross)
    if buy:
        cost=gross+commission
        gain=n*target-fee(a,"SELL",n*target)-cost-up(cost,num(a["cash_bps"],0,10000))
        require(gain>=policy.min_gain)
    ts=evidence.timestamp(quote["timestamp"])
    intent=OrderIntent(k,side,n,lot,Decimal(gross)/100,ts,True,True,True,True)
    require(validate_intent(intent,ExecutionConfig(minimum_lot_only=False),now)==("live_trading_disabled",))
    at=evidence.timestamp(a["at"])
    end=min(at+timedelta(seconds=30),ts+timedelta(seconds=60),evidence.timestamp(a["session_end"]))
    require(now<end and evidence.timestamp(quote["received_at"])<end)
    root=evidence.digest([decision.observation,asdict(policy),limit,commission])
    key=deterministic_intent_id(a["account"],root,k,side,n)
    return Draft(key,k,r["name"],side,n//lot,n,limit,gross,commission,gain if buy else None,
                 "Сценарий выше денежного порога" if buy else "Пересмотр подтвердил отмену тезиса",
                 evidence.timestamp(quote["received_at"]).isoformat(),end.isoformat())


def plan(snapshot,now,policy=Policy()):
    try:
        return calculate(*snapshot,now,policy)
    except (ValueError,TypeError,ArithmeticError,KeyError,IndexError,AttributeError,OverflowError):
        return None


def current(draft,snapshot,now,policy=Policy()):
    return isinstance(draft,Draft) and plan(snapshot,now,policy)==draft


def select(snapshots,now,policy=Policy()):
    """One draft per account revision. No reuse of cash between alternatives."""
    try:
        book=None
        options={}
        for s in snapshots:
            revision=evidence.digest(s[0])
            require(book is None or book==revision)
            book=revision
            d=plan(s,now,policy)
            if d:
                require(options.setdefault(d.ticker,d)==d)
        return min(options.values(),default=None,
                   key=lambda d:(d.side!="SELL",-(d.excess or 0),d.ticker))
    except (KeyError,IndexError,TypeError,ValueError):
        return None
