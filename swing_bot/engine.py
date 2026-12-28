"""Research-only, synthetic replay. No provider, account or order transport."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal as D, ROUND_CEILING
from hashlib import sha256
import json
import re

START = 10_000_000  # kopecks, 100000 RUB, independently for each sleeve
FEE_BP = 30         # deliberately conservative illustrative per-side all-in cost
BORROW_APR = D("0.13")  # illustrative, not verified account terms
MAX_POS = 5
NAME = re.compile(r"[A-Z0-9]{1,12}")
RULES = {
    # completed bar count, breakout lookback, momentum lookback, volume ratio,
    # max exchange sessions inclusive, bar size minutes, stop ATR, target ATR
    "intraday": (12, 8, 4, D("1.3"), 1, 15, 2, 3),
    "short_1_5": (24, 12, 8, D("1.2"), 5, 60, 2, 3),
    "medium_2_8w": (42, 20, 20, D("1.0"), 40, 1440, 3, 5),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def signature(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def stamp(value):
    t = datetime.fromisoformat(value)
    require(t.tzinfo is not None, "timezone_required")
    return t.astimezone(timezone.utc)


def positive(n):
    return type(n) is int and n > 0


def fee(amount):
    return (abs(amount)*FEE_BP+9999)//10000


def validate_ideas(ideas):
    require(isinstance(ideas, dict) and 0 < len(ideas) <= 100, "universe")
    for ticker, row in ideas.items():
        require(bool(NAME.fullmatch(ticker)) and row.get("direction") in ("LONG", "SHORT"), "idea_identity")
        require(row.get("thesis") in ("WATCH", "ACTIVE", "INVALID"), "idea_state")
        stamp(row["known_at"])
    return ideas


def signal(mode, direction, bars, now, session=None):
    """Fixed hypothesis. All bars and reference index values must be aligned and closed."""
    count, breakout, momentum, vratio, _, minutes, stop, target = RULES[mode]
    if len(bars) != count:
        return None, "insufficient_bars"
    times = [stamp(b["end"]) for b in bars]
    if not all(t <= now for t in times) or any(t >= u for t,u in zip(times,times[1:])):
        return None, "future_or_unordered_bar"
    if any(not positive(b.get(k)) for b in bars for k in ("open","high","low","close","volume","index")):
        return None, "bad_bar"
    if any(b["low"] > min(b["open"],b["close"]) or b["high"] < max(b["open"],b["close"]) for b in bars):
        return None, "bad_ohlc"
    # Synthetic session ordinals/slots are explicit, not inferred from wall clock.
    if any(type(b.get("seq")) is not int or type(b.get("session")) is not int or b["session"] < 1 for b in bars):
        return None, "bad_sequence"
    if any(b["seq"]+1 != a["seq"] or b["session"]>a["session"] for b,a in zip(bars,bars[1:])):
        return None, "gap"
    if session is not None and bars[-1]["session"] != session - int(minutes==1440):
        return None,"bar_session_mismatch"
    if any(a["session"]-b["session"]>1 for b,a in zip(bars,bars[1:])):
        return None,"session_gap"
    if minutes==1440 and any(b["session"]+1!=a["session"] for b,a in zip(bars,bars[1:])):
        return None,"daily_gap"
    if minutes!=1440 and any(b["session"]==a["session"] and (stamp(a["end"])-stamp(b["end"])).total_seconds()!=minutes*60
                             for b,a in zip(bars,bars[1:])):
        return None,"intraday_gap"
    # Paired index close supplies timestamped relative strength, no look-ahead.
    if (now-times[-1]).total_seconds() > (minutes*60+120 if minutes<1440 else 96*3600):
        return None,"stale_bar"
    if any(stamp(b["known_at"]) < t or stamp(b["known_at"]) > now for b,t in zip(bars,times)):
        return None,"unknown_at_decision"
    if any(b.get("index_end") != b["end"] for b in bars):
        return None,"reference_not_aligned"
    sign = 1 if direction=="LONG" else -1
    prev = bars[-momentum-1]
    end = bars[-1]
    rel = D(end["close"])/prev["close"]-D(end["index"])/prev["index"]
    level = max(b["high"] for b in bars[-breakout-1:-1]) if sign==1 else min(b["low"] for b in bars[-breakout-1:-1])
    vol_avg=D(sum(b["volume"] for b in bars[-breakout-1:-1]))/breakout
    if sign*(end["close"]-level)<=0 or sign*rel<=0 or D(end["volume"]) < vratio*vol_avg:
        return None,"no_confirmation"
    tr = [max(b["high"]-b["low"],abs(b["high"]-a["close"]),abs(b["low"]-a["close"]))
          for a,b in zip(bars[-11:-1],bars[-10:])]
    atr=max(1,(sum(tr)+len(tr)-1)//len(tr))
    return dict(direction=direction,bar_at=end["end"],risk=stop*atr,reward=target*atr,
                relative_bp=str((rel*sign*10000).quantize(D("0.01")))), "confirmed"


@dataclass
class Book:
    mode: str
    cash: int = START
    positions: dict = field(default_factory=dict)
    pending: dict = field(default_factory=dict)
    consumed: dict = field(default_factory=dict)
    trades: list = field(default_factory=list)
    reasons: Counter = field(default_factory=Counter)
    fees: int = 0
    borrow: int = 0
    turnover: int = 0
    peak: int = START
    worst_bp: int = 0
    last_at: datetime | None = None
    marks: dict = field(default_factory=dict)
    borrow_exact: D = D(0)
    last_fresh: set = field(default_factory=set)

    def accrue(self, now):
        if self.last_at is not None:
            seconds=D(str((now-self.last_at).total_seconds()))
            for k,p in self.positions.items():
                if p["qty"]<0:
                    self.borrow_exact += D(-p["qty"])*self.marks[k]["ask"]*BORROW_APR*seconds/(365*86400)
        total=int(self.borrow_exact.to_integral_value(rounding=ROUND_CEILING))
        self.cash -= total-self.borrow
        self.borrow=total
        self.last_at=now

    def net(self):
        value=self.cash
        for k,p in self.positions.items():
            n=p["qty"]
            liquidation=n*self.marks[k]["bid" if n>0 else "ask"]
            value += liquidation-fee(liquidation)
        return value

    def close(self,k,quote,now,reason):
        p=self.positions[k]
        requested=p["qty"]
        available=quote["depth_lots"]*quote["lot"]
        n=min(abs(requested),available)*(1 if requested>0 else -1)
        if not n or abs(n)%quote["lot"]:
            p["exit_due"]=reason
            self.reasons["exit_depth_block"]+=1
            return
        final=n==requested
        entry_fee=p["entry_fee"] if final else p["entry_fee"]*abs(n)//abs(requested)
        price=quote["bid" if n>0 else "ask"]
        amount=abs(price*n); charge=fee(amount)
        self.cash+=n*price-charge
        self.fees+=charge; self.turnover+=amount
        self.trades.append(dict(action="CLOSE" if final else "PARTIAL_CLOSE",ticker=k,direction=p["direction"],shares=abs(n),
                                at=now.isoformat(),price_kop=price,fee_kop=charge,reason=reason,
                                entry_price_kop=p["entry"],price_net_fees_kop=n*(price-p["entry"])-charge-entry_fee))
        if final:
            self.positions.pop(k)
        else:
            p.update(qty=requested-n,entry_fee=p["entry_fee"]-entry_fee,exit_due=reason)
            self.reasons["partial_exit"]+=1
        self.pending.pop(k,None)

    def enter(self,k,order,quote,now,session):
        sign=1 if order["direction"]=="LONG" else -1
        price=quote["ask" if sign>0 else "bid"]; lot=quote["lot"]
        if len(self.positions)>=MAX_POS or self.net()<=0:
            return False
        # Max 10% synthetic equity/notional per idea, no leverage. For shorts
        # reserve proceeds plus 100% own cash; neither can fund other entries.
        short_reserve=sum(2*abs(p["qty"])*self.marks[t]["ask"] for t,p in self.positions.items() if p["qty"]<0)
        free=self.cash-short_reserve
        budget=min(self.net()//10, max(0, free-100))
        risk_unit=order["risk"]+fee(price)*2
        shares=min(budget//(lot*price),self.net()//200//(lot*risk_unit),quote["depth_lots"])*lot
        if sign<0:
            shares=min(shares,quote["synthetic_borrow_shares"]//lot*lot)
        if shares<=0:
            return False
        amount=shares*price; charge=fee(amount)
        # Short sale credits bid, but both collateral legs are valued at ask.
        required = amount if sign>0 else 2*shares*quote["ask"]-amount
        if required+charge>free:
            return False
        n=shares*sign
        self.cash-=n*price+charge; self.fees+=charge; self.turnover+=amount
        self.positions[k]=dict(qty=n,direction=order["direction"],entry=price,entry_fee=charge,
                                risk=order["risk"],reward=order["reward"],session=session,at=now.isoformat())
        self.trades.append(dict(action="OPEN",ticker=k,direction=order["direction"],shares=shares,
                                at=now.isoformat(),price_kop=price,fee_kop=charge,reason="confirmed_next_quote"))
        return True

    def step(self, step, ideas):
        now=stamp(step["at"]); session=step["session"]; remaining=step["minutes_to_close"]
        self.accrue(now)
        quotes={}
        for k in ideas:
            q=step["quotes"].get(k)
            if not q or not valid_quote(q,now):
                self.reasons["missing_or_invalid_quote"]+=1
            elif stamp(q["at"])!=now:
                self.reasons["async_quote"]+=1
            elif k in self.marks and q["lot"]!=self.marks[k]["lot"]:
                self.reasons["lot_change"]+=1
            else:
                quotes[k]=q
        self.marks.update(quotes)
        self.last_fresh=set(quotes)
        max_sessions=RULES[self.mode][4]
        short_reserve=sum(2*abs(p["qty"])*self.marks[k]["ask"] for k,p in self.positions.items() if p["qty"]<0)
        stress=self.cash<short_reserve or self.net()<=0
        for k,p in list(self.positions.items()):
            q=quotes.get(k); n=p["qty"]
            reason=None
            if stress:
                reason="capital_stress"
            elif ideas.get(k,{}).get("thesis")=="INVALID" or ideas.get(k,{}).get("direction")!=p["direction"]:
                reason="thesis_invalid"
            elif self.mode=="intraday" and session>p["session"]:
                reason="missed_session_exit"
            elif session-p["session"]+1>=max_sessions and (remaining<=10 or session-p["session"]>=max_sessions):
                reason="time_exit"
            if reason:
                p["exit_due"]=reason
            if not q:
                self.reasons["unresolved_mark"]+=1
                continue
            if n<0 and q["synthetic_borrow_shares"]<abs(n):
                p.setdefault("exit_due","borrow_recall")
            if self.mode=="intraday" and remaining<=10:
                p.setdefault("exit_due","session_exit")
            move=(q["bid"]-p["entry"]) if n>0 else (p["entry"]-q["ask"])
            reason=p.get("exit_due") or ("stop" if move<=-p["risk"] else "target" if move>=p["reward"] else None)
            if reason:
                self.close(k,q,now,reason)

        # Do not size fresh risk on stale marks or an unfinished liquidation.
        blocked = stress or any(k not in quotes or "exit_due" in p for k,p in self.positions.items())
        if blocked:
            self.reasons["risk_block_steps"]+=1
        # Execute a pending intent only on a strictly later, eligible quote.
        for k,o in sorted(self.pending.items(), key=lambda item:(-D(item[1]["relative_bp"]),item[0])):
            self.pending.pop(k)
            q=quotes.get(k); idea=ideas.get(k,{})
            if (blocked or k in self.positions or not q or stamp(q["at"])<=stamp(o["decided_at"])
                    or now<=stamp(o["decided_at"]) or (now-stamp(o["decided_at"])).total_seconds()>900
                    or session!=o["session"] or remaining<=40 or idea.get("thesis")!="ACTIVE"
                    or idea.get("direction")!=o["direction"] or stamp(idea["known_at"])>now
                    or not regime_ok(step,self.mode,o["direction"],now)):
                self.reasons["pending_expired_or_invalid"]+=1
                continue
            if abs(q["ask" if o["direction"]=="LONG" else "bid"]-o["decision_price"])*2>o["risk"]:
                self.reasons["entry_drift"]+=1
                continue
            self.reasons["paper_fill" if self.enter(k,o,q,now,session) else "risk_or_size_block"]+=1
        # A close and a new intent can share a step, never a new fill on same quote.
        for k,idea in sorted(ideas.items()):
            if blocked or k in self.positions or k not in quotes or remaining<=40 or idea["thesis"]!="ACTIVE" or stamp(idea["known_at"])>now:
                continue
            if not regime_ok(step,self.mode,idea["direction"],now):
                self.reasons["regime_block"]+=1
                continue
            bars=step["frames"].get(k,{}).get(self.mode,[])
            if not bars:
                self.reasons["missing_frame"]+=1
                continue
            end=bars[-1]["end"]
            if self.consumed.get(k) and stamp(end)<=stamp(self.consumed[k]):
                continue
            s,reason=signal(self.mode,idea["direction"],bars,now,session)
            self.reasons[reason]+=1
            if reason in ("confirmed","no_confirmation"):
                self.consumed[k]=end
            if s:
                self.pending[k]=dict(s,decided_at=now.isoformat(),session=session,
                                     decision_price=quotes[k]["ask" if s["direction"]=="LONG" else "bid"])
        # Mark-to-liquidation, but never claim complete NAV if some position
        # lacks a fresh quote; use preceding mark only for conservative internal risk.
        complete=all(k in quotes for k in self.positions)
        if complete:
            equity=self.net();self.peak=max(self.peak,equity)
            self.worst_bp=max(self.worst_bp,(self.peak-equity)*10000//self.peak)

    def result(self):
        complete=all(k in self.last_fresh for k in self.positions)
        return dict(start_kop=START,net_mark_after_exit_fee_kop=self.net() if complete else None,mark_is_execution=False,
                    max_drawdown_bp=self.worst_bp,drawdown_complete=not bool(self.reasons["unresolved_mark"]),
                    cash_kop=self.cash,fee_kop=self.fees,short_borrow_kop=self.borrow,turnover_kop=self.turnover,
                    opens=sum(t["action"]=="OPEN" for t in self.trades),
                    closes=sum(t["action"]=="CLOSE" for t in self.trades),
                    partial_closes=sum(t["action"]=="PARTIAL_CLOSE" for t in self.trades),
                    open_positions=len(self.positions),pending=len(self.pending),
                    unresolved=sum(k not in self.last_fresh or "exit_due" in p for k,p in self.positions.items()),
                    reasons=dict(self.reasons),trades=self.trades)


def regime_ok(step,mode,direction,now):
    rg=step.get("regime",{}).get(mode,{})
    return (rg.get("value") in ("UP","DOWN","RANGE") and bool(rg.get("at")) and 0<=(now-stamp(rg["at"])).total_seconds()<=300
            and not (rg["value"]=="UP" and direction=="SHORT")
            and not (rg["value"]=="DOWN" and direction=="LONG"))


def valid_quote(q,now):
    if not all(positive(q.get(k)) for k in ("bid","ask","lot","depth_lots")):
        return False
    if type(q.get("synthetic_borrow_shares")) is not int or q["synthetic_borrow_shares"]<0:
        return False
    return (bool(q.get("at")) and 0<= (now-stamp(q["at"])).total_seconds()<=60 and q["bid"]<=q["ask"]
            and (q["ask"]-q["bid"])*200 <= (q["ask"]+q["bid"])*D("0.5")
            and q.get("events_clear") is True)


def benchmark_mark(step,now):
    b=step.get("benchmark",{})
    if not b or not all(positive(b.get(k)) for k in ("stock","bond")) or not b.get("at") or stamp(b["at"])!=now:
        return None
    return b


def run(packet):
    require(packet.get("schema")=="swing-synthetic/1" and packet.get("synthetic") is True
            and packet.get("trade_enabled") is False,"synthetic_only")
    ideas=validate_ideas(packet["ideas"]); books={m:Book(m) for m in RULES}
    last=None; session=0; prior_remaining=1440;first_benchmark=None;last_benchmark=None
    for step in packet["steps"]:
        now=stamp(step["at"])
        require(last is None or now>last,"nonmonotonic_replay")
        require(type(step["session"]) is int and step["session"]>=1 and step["session"]>=session
                and (session==0 or step["session"]<=session+1),"session_sequence")
        require(type(step["minutes_to_close"]) is int and 0<=step["minutes_to_close"]<=1440,"session_clock")
        require(step["session"]!=session or step["minutes_to_close"]<=prior_remaining,"close_clock_reversal")
        if session==step["session"]:
            require((now-last).total_seconds()==60*(prior_remaining-step["minutes_to_close"]), "session_clock")
        elif last is not None:
            require((now-last).total_seconds()>60*prior_remaining, "overlapping_session")
        prior_remaining=step["minutes_to_close"]
        benchmark=benchmark_mark(step,now)
        if last is None:
            first_benchmark=benchmark
        last_benchmark=benchmark
        # Thesis revisions are timestamped, never read from future.
        for k,row in step.get("idea_updates",{}).items():
            require(k in ideas and stamp(ideas[k]["known_at"])<stamp(row["known_at"])<=now,"revision_clock")
            ideas={**ideas,k:row};validate_ideas(ideas)
        require(set(step["quotes"])<=set(ideas) and set(step["frames"])<=set(ideas),"unknown_symbol")
        last=now;session=step["session"]
        for b in books.values():
            b.step(step,ideas)
    require(last is not None,"empty_replay")
    benchmarks={"cash_net_bp":0,"synthetic_stock_proxy_gross_bp":None,"synthetic_bond_proxy_gross_bp":None,
                "original_portfolio_same_start_bp":None,"real_comparison_available":False}
    if first_benchmark and last_benchmark:
        for k in ("stock","bond"):
            benchmarks[f"synthetic_{k}_proxy_gross_bp"]=str((D(last_benchmark[k])/first_benchmark[k]-1).quantize(D("0.000001"))*10000)
    models={k:b.result() for k,b in books.items()}
    for v in models.values():
        mark=v["net_mark_after_exit_fee_kop"]
        v["net_return_bp"]=None if mark is None else str((D(mark)/START-1)*10000)
    return dict(schema="swing-report/1",research_only=True,trade_enabled=False,synthetic_only=True,
                verified_edge=False,input_sha256=signature(packet),fee_bp_each_side=FEE_BP,
                short_borrow_apr=str(BORROW_APR),benchmarks=benchmarks,models=models)
