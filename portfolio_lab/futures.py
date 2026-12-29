"""Lab mixed-v2. Synthetic linear RUB hedge only. Money in integer kopecks."""
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .book import START, fee
from .sessions import digest

VERSION = "mixed-v2"
WATCH = {"MMH7":"Индекс МосБиржи мини", "GNH7":"Золото мини",
         "S1H7":"Серебро мини", "BMH7":"Нефть Brent мини"}


@dataclass(frozen=True)
class Spec:
    code: str
    name: str
    tick: int
    tick_kop: int
    multiplier: int
    last_session: int
    settlement_session: int
    family: str = "TEST_INDEX"
    board: str = "TEST"
    kind: str = "dated_cash"
    currency: str = "RUB"
    settlement_currency: str = "RUB"
    lot: int = 1


# Fixed test instruments. No supplied JSON can extend this registry.
SPECS = {s.code:s for s in (
    Spec("TESTA","Учебный индекс малый",2,200,100,10,11),
    Spec("TESTB","Учебный индекс обычный",2,600,300,10,11),
    Spec("TESTC","Учебный индекс следующий",2,200,100,30,31))}
# Synthetic UTC clock, independent of quotes and incoming clearing receipts.
EPOCH = 1797768000
SESSIONS = tuple((d, EPOCH+(d-1)*86400, EPOCH+(d-1)*86400+3600)
                 for d in range(1,32))
# Trading ordinal, accounting ordinal, event time, receipt deadline.
SLOTS = tuple((d,d+1,start+178,start+180) for d,start,_ in SESSIONS)
TIMETABLE = "7c5febd33237244a7c0d7a4e7f643b51f8fca7432c2cd9fd73a4f8f038672308"
MANIFEST = digest([VERSION,[asdict(s) for s in SPECS.values()],START,TIMETABLE])


def expected(code,slot):
    day,accounting,at,deadline=slot
    return dict(id=f"{code}/{day}/1",code=code,trading_session=day,
                settlement_session=accounting,at=at,published_at=at+1,
                known_at=deadline,revision=1,source="fixture_clearing",
                final=day==SPECS[code].settlement_session)


def clearing_issue(old,event):
    p=old["pos"]
    t=event["at"]
    row=event.get("clearing")
    if "clearings" in event or "settlement" in event:
        return "ambiguous_receipt"
    if old.get("lock"):
        return old["lock"]
    if event.get("timetable")!=TIMETABLE or digest([SESSIONS,SLOTS])!=TIMETABLE:
        return "timetable"
    if not any(day==event["day"] and start<=t<stop for day,start,stop in SESSIONS):
        return "session_clock"
    due=[slot for slot in SLOTS if p and old["at"]<slot[2]<=t]
    if not due:
        return "unexpected_clearing" if row is not None else None
    slot=due[0]
    header=expected(p["code"],slot)
    if row is None:
        return "settlement_missing" if header["final"] else "clearing_missing"
    if len(due)!=1 or t!=slot[3] or not isinstance(row,dict):
        return "clearing_clock"
    if (set(row)!=set(header)|{"price","settlement_fee"}
            or digest({k:row[k] for k in header})!=digest(header)
            or not positive(row["price"]) or row["price"]%SPECS[p["code"]].tick
            or type(row["settlement_fee"]) is not int or row["settlement_fee"]<0
            or (not header["final"] and row["settlement_fee"]!=0)):
        return "clearing_conflict"


def usd_scenario(side,base,mark,margin,fx,t):
    """Non-tradable fixture. Cents/oz, 0.1 oz, one-cent tick, kopecks/USD."""
    if (type(side) is not int or side not in (-1,1)
            or not all(positive(x) and x<=10**10 for x in (base,mark,margin,t))
            or not isinstance(fx,dict) or not positive(fx.get("rate"))
            or fx["rate"]>10**6 or not positive(fx.get("at"))
            or not positive(fx.get("known_at"))
            or not t-30<=fx["at"]<=fx["known_at"]<=t
            or fx.get("source")!="fixture" or fx.get("unit")!="kop/USD"):
        raise ValueError("fx_unknown")
    rate=fx["rate"]
    # One tick = 1/1000 USD per contract. Round each VM once, ties away from zero.
    delta=side*(mark-base)*rate
    vm=(1 if delta>=0 else -1)*((abs(delta)+500)//1000)
    # Adverse 10% quote move rounded away, 10% more expensive USD, doubled RUB margin.
    shock=((mark+9)//10)*rate*11
    loss=(shock+9999)//10000
    return dict(vm=vm,adverse_vm=loss,reserve=2*margin+loss,eligible=False)


@dataclass(frozen=True)
class Quote:
    code: str
    at: int
    bid: int
    ask: int
    depth_bid: int = 1
    depth_ask: int = 1
    broker_long: int = 30000
    broker_short: int = 40000
    exchange_long: int = 28000
    exchange_short: int = 38000
    exchange_fee: int = 10
    clearing_fee: int = 5
    sell_bp: int = 8
    buy_bp: int = 0
    slip_ticks: int = 1
    conversion_fee: int = 0
    currency: str = "RUB"
    depth_unit: str = "contracts"
    source: str = "fixture"
    permission: bool = True
    tradable: bool = True


def positive(x):
    return type(x) is int and x>0


def check(q,t):
    if not isinstance(q,Quote) or q.code not in SPECS:
        return "unknown_contract"
    s = SPECS[q.code]
    if q.source!="fixture" or q.permission is not True or q.tradable is not True:
        return "permission_or_session"
    if not positive(q.at) or q.at!=t:
        return "stale_or_future"
    if q.currency!="RUB" or q.depth_unit!="contracts":
        return "units_or_fx"
    if not all(positive(v) for v in (q.bid,q.ask,q.depth_bid,q.depth_ask,
            q.broker_long,q.broker_short,q.exchange_long,q.exchange_short)):
        return "quote_depth_margin"
    if any(type(v) is not int or v<0 for v in (q.exchange_fee,q.clearing_fee,
            q.sell_bp,q.buy_bp,q.slip_ticks,q.conversion_fee)):
        return "cost_unknown"
    if (q.bid%s.tick or q.ask%s.tick or not q.slip_ticks*s.tick<q.bid<q.ask
            or q.ask-q.bid>2*s.tick):
        return "spread_or_tick"


def money(s,points):
    if type(points) is not int or points%s.tick:
        raise ValueError("off_tick")
    return points//s.tick*s.tick_kop


def execution(q,side):
    s = SPECS[q.code]
    px = (q.ask if side>0 else q.bid)+side*q.slip_ticks*s.tick
    cost = fee(money(s,px),q.buy_bp if side>0 else q.sell_bp)
    return px,cost+q.exchange_fee+q.clearing_fee+q.conversion_fee


def initial():
    return dict(vm=0,fees=0,pos=None,peak=START,drawdown=0,plan=None)


def assess(b,stock,q):
    r = stock["risk_cost"]
    cash = round(stock["cash_rub"]*100)+b["vm"]-b["fees"]
    base = START+round(stock["net_pnl_rub"]*100)
    free = r["free_kop"]+b["vm"]-b["fees"]
    p = b["pos"]
    margin = exposure = residual = exit_fee = 0
    if p:
        side = p["side"]
        s = SPECS[p["code"]]
        px,exit_fee = execution(q,-side)
        residual = side*money(s,px-p["mark"])
        exposure = side*money(s,q.ask)
        margin = (max(q.broker_long,q.exchange_long) if side>0
                  else max(q.broker_short,q.exchange_short))
    nav = base+b["vm"]-b["fees"]+residual-exit_fee
    gross = r["gross_kop"]+abs(exposure)
    net = r["net_kop"]+exposure
    adverse = fee(abs(exposure),1000)
    # Do not pledge any positive unrealized VM. Reserve a second entry fee for stress.
    remaining = free+min(0,residual)-2*margin-adverse-2*exit_fee-(p["fee"] if p else 0)
    deficit = max(0,fee(max(nav,0),1500)-remaining)
    breaches = [key for key,hit in (
        ("stock_risk",r["margin_breach"] or r["sector_breach"]),
        ("capital",nav<=0),("combined_gross",gross>nav),
        ("single",100*abs(exposure)>15*nav),("futures_gross",4*abs(exposure)>nav),
        ("margin",20*margin>nav),("reserve",deficit>0),
        ("hedge_drift",p and abs(net)>=abs(r["net_kop"]))) if hit]
    return dict(nav=nav,stock_nav=base,cash=cash,margin=margin,stress_margin=2*margin,
                free_stressed=remaining,deficit=deficit,gross=gross,net=net,
                signed_notional=exposure,vm=b["vm"],fees=b["fees"],residual=residual,
                exit_fee=exit_fee,adverse_vm=adverse,breaches=breaches)


def transition(old,event):
    """One immutable observation. Only synthetic test calendar ordinals accepted."""
    b=deepcopy(old)
    stock,t,day=event["stock"],event["at"],event["day"]
    if (not positive(t) or t<=old.get("at",0) or not positive(day)
            or not old.get("day",day)<=day<=old.get("day",day)+1
            or stock.get("reason")!="signed_synthetic"
            or datetime.fromisoformat(stock["at"]).tzinfo is None
            or datetime.fromisoformat(stock["at"]).timestamp()!=t):
        raise ValueError("history_or_stock")
    r=stock["risk_cost"]
    if (not all(type(r[k]) is int for k in ("gross_kop","net_kop","free_kop",
            "margin_kop","short_kop","close_fee_kop","pending_kop"))
            or r["gross_kop"]!=r["net_kop"]+2*r["short_kop"]
            or min(r["short_kop"],r["margin_kop"],r["close_fee_kop"])<0
            or r["gross_kop"]<abs(r["net_kop"])
            or round(stock["cash_rub"]*100)+r["net_kop"]+r["pending_kop"]-r["close_fee_kop"]
               !=START+round(stock["net_pnl_rub"]*100)
            or r["free_kop"]>round(stock["cash_rub"]*100)-r["margin_kop"]-r["short_kop"]-r["close_fee_kop"]):
        raise ValueError("stock_reconciliation")
    if type(event.get("session_open")) is not bool:
        raise ValueError("session_status")
    b.update(at=t,day=day)
    issue=clearing_issue(old,event)
    if issue:
        b.update(lock=issue,incomplete=True,plan=None)
        return b,dict(status="urgent",nav=None,action="locked",reason=issue,
                      drawdown_complete=False,vm=b["vm"])
    quotes={q.code:q for q in event["quotes"]}
    if len(quotes)!=len(event["quotes"]):
        raise ValueError("duplicate_contract")
    if not event["session_open"]:
        quotes={}
    plan=b.pop("plan",None)
    b["plan"]=None
    p=b["pos"]
    reasons={}
    action="hold"
    clearing=event.get("clearing")
    if clearing is not None:
        s=SPECS[p["code"]]
        b["vm"]+=p["side"]*money(s,clearing["price"]-p["mark"])
        p["mark"]=clearing["price"]
        action="clear"
        if clearing["final"]:
            if type(clearing.get("settlement_fee")) is not int or clearing["settlement_fee"]<0:
                raise ValueError("settlement_fee")
            b["fees"]+=clearing["settlement_fee"]
            b["pos"]=None
            p=None
            action="settled"
    if p:
        s=SPECS[p["code"]]
        q=quotes.get(p["code"])
        if day>s.last_session or check(q,t):
            b["plan"]=plan if plan=="close" else None
            b["incomplete"]=True
            return b,dict(status="urgent",nav=None,action="locked",vm=b["vm"],drawdown_complete=False,
                          reason="settlement_missing" if day>s.last_session else check(q,t))
        risk=assess(b,stock,q)
        if plan=="close" or day>=s.last_session-2 or risk["breaches"]:
            if plan=="close":
                px,cost=execution(q,-p["side"])
                b["vm"]+=p["side"]*money(s,px-p["mark"])
                b["fees"]+=cost
                b["pos"]=None
                action="closed"
            else:
                b["plan"]="close"
                action="exit_due"
    elif action!="settled" and not assess(b,stock,None)["breaches"]:
        net=stock["risk_cost"]["net_kop"]
        side=-1 if net>0 else 1
        candidates=[]
        for code,q in quotes.items():
            problem=check(q,t)
            if problem:
                reasons[code]=problem
                continue
            s=SPECS[code]
            if day>=s.last_session-2:
                reasons[code]="expiry_cutoff"
                continue
            px,cost=execution(q,side)
            trial=dict(b,pos=dict(code=code,side=side,mark=px,fee=cost),fees=b["fees"]+cost)
            risk=assess(trial,stock,q)
            # Synthetic one-factor stress only, no cross-factor netting.
            improvement=fee(abs(net),1000)-fee(abs(risk["net"]),1000)
            if risk["breaches"] or improvement<=2*(cost+risk["exit_fee"]+abs(risk["residual"])):
                reasons[code]=(risk["breaches"] or ["no_hedge_benefit"])[0]
                continue
            candidates.append((abs(risk["signed_notional"]),s.last_session,code,trial))
        if candidates and event.get("factor")=="TEST_INDEX":
            _,_,code,trial=min(candidates)
            intent=dict(code=code,side=side)
            if (not any(at<=t<deadline for _,_,at,deadline in SLOTS) and plan==intent and day==old["day"] and t-old["at"]<=300):
                b=trial
                action="opened"
            else:
                b["plan"]=intent
                action="planned"
        elif candidates:
            reasons["factor"]="unknown"
    p=b["pos"]
    risk=assess(b,stock,quotes[p["code"]] if p else None)
    b["peak"]=max(b["peak"],risk["nav"])
    b["drawdown"]=max(b["drawdown"],1-risk["nav"]/b["peak"])
    if p and (event.get("exit") is True or event.get("factor")!="TEST_INDEX"):
        b["plan"]="close"
    return b,dict(risk,status="urgent" if risk["breaches"] or b["plan"]=="close" else "synthetic_only",
                  action=action,drawdown=b["drawdown"],drawdown_complete=not b.get("incomplete",False),
                  rejected=reasons,
                  contract=SPECS[p["code"]].name if p else None)


def record(db,event):
    """Append under a write lock. Recompute the journal to reject inconsistent history."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA application_id").fetchone()[0]!=60103:
            if db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                raise ValueError("foreign_database")
            db.execute("PRAGMA application_id=60103")
            db.execute("CREATE TABLE conflicts(at INTEGER, hash TEXT UNIQUE)")
            db.execute("CREATE TABLE mixed(at INTEGER PRIMARY KEY, payload TEXT, chain TEXT)")
        b=initial()
        chain=MANIFEST
        raw=json.dumps(dict(event,quotes=[asdict(q) for q in event["quotes"]]),
                       sort_keys=True,allow_nan=False)
        duplicate=conflict=None
        for at,payload,stored in db.execute("SELECT * FROM mixed ORDER BY at"):
            chain=digest([chain,payload])
            item=json.loads(payload)
            if stored!=chain or item["at"]!=at:
                raise ValueError("history")
            item["quotes"]=[Quote(**q) for q in item["quotes"]]
            b,report=transition(b,item)
            if at==event["at"]:
                if raw!=payload:
                    conflict="revision"
                duplicate=report
        if conflict or (not duplicate and event["at"]<=b.get("at",0)):
            db.execute("INSERT OR IGNORE INTO conflicts VALUES (?,?)",(event["at"],digest(raw)))
        if db.execute("SELECT 1 FROM conflicts LIMIT 1").fetchone():
            return dict(status="urgent",action="locked",nav=None,reason="history_conflict",
                        drawdown_complete=False)
        if duplicate is not None:
            return duplicate
        b,report=transition(b,event)
        db.execute("INSERT INTO mixed VALUES (?,?,?)",(event["at"],raw,digest([chain,raw])))
        return report


def demo_run(root,source,fixture,run,weights):
    rows=[]
    with TemporaryDirectory() as tmp, closing(sqlite3.connect(root/"mixed-v2.sqlite")) as db:
        for i in range(5):
            packet=fixture(i,source)
            result=run(json.dumps(packet).encode(),Path(tmp)/"signed-v5.sqlite",signed=True,
                       exact=lambda s,state:weights(s,state,source,True))
            stock=result["models"]["control"]
            t=int(datetime.fromisoformat(result["as_of"]).timestamp())
            event=dict(timetable=TIMETABLE,at=t,day=1,session_open=True,stock=stock,evidence=digest(packet),factor="TEST_INDEX",
                       quotes=[Quote(code,t,1000-i*2,1002-i*2) for code in ("TESTA","TESTB")])
            if i==3:
                event.update(exit=True,clearing=dict(expected("TESTA",SLOTS[0]),price=996,settlement_fee=0))
            rows.append(record(db,event))
    fx=dict(source="fixture",unit="kop/USD",at=t-2,known_at=t-1,rate=9550)
    return dict(usd_stress_only=usd_scenario(-1,99990,100000,30000,fx,t),
                status="urgent" if rows[-1]["status"]=="urgent" else "synthetic_only",trade_enabled=False,real_eligible=0,external_calls=0,
                version=VERSION,manifest=MANIFEST,timetable=TIMETABLE,start_kop=START,unit="копейки",
                watch=WATCH,watch_reason="Нет проверенных спецификаций, допуска и ГО",
                steps=rows,synthetic_benchmarks=result["benchmarks"])
