"""Forward-only lead/lag research; no broker or order interfaces."""
from dataclasses import dataclass
from math import isfinite, sqrt, log
from collections import Counter

SYMBOLS = tuple(s+"@MISX" for s in ("VKCO","SBER","YDEX","GAZP","LKOH","T","OZON","VTBR","GMKN","ROSN")) + ("SBERF@RTSX","GAZPF@RTSX")
FOLLOWERS = frozenset(s for s in SYMBOLS if s.endswith("@MISX"))
STEP = 15
LAGS = (1, 2, 4)
MAX_AGE = 5
CLOCK_SKEW = .25
SALE_FEE = .0028
BUFFER = .0005 # additional conservative hurdle, not an actual cost estimate

@dataclass(frozen=True)
class Book:
    bid: float
    ask: float
    bid_time: float
    ask_time: float

    @property
    def mid(self):
        return (self.bid + self.ask)/2

class Quotes:
    """Track only explicit timed sides; never refresh stale prices on partial messages."""
    def __init__(self):
        self.sides = {}
        self.last = {}
        self.counts = Counter()

    def update(self, symbol, source, received, fields):
        if symbol not in SYMBOLS or not all(isfinite(x) for x in (source, received)) or not -CLOCK_SKEW <= received-source <= MAX_AGE:
            self.counts["bad_message_time_or_symbol"] += 1
            return
        prev = self.last.get(symbol)
        if prev is not None and source < prev:
            self.counts["out_of_order_message"] += 1
            return
        self.last[symbol] = source
        d = self.sides.setdefault(symbol,{})
        for side in ("bid","ask"):
            if side not in fields and side+"_time" not in fields:
                continue
            stamp = fields.get(side+"_time")
            old = d.get(side)
            price = fields.get(side)
            if stamp is None or not isfinite(stamp) or stamp > received+CLOCK_SKEW:
                d.pop(side,None)
                self.counts["invalid_side_time"] += 1
                continue
            if old and stamp < old[0]:
                self.counts["out_of_order_side"] += 1
                continue
            if price is None and old and stamp == old[0]:
                continue # time-only update of same timestamp
            if price is not None and (not isfinite(price) or price <= 0):
                price = None
            if old and stamp == old[0] and old[1] != price:
                price = None # conflict at same source time; wait for new timestamp
            d[side] = (stamp,price)
        self.counts["accepted_message"] += 1

    def snapshot(self, cut):
        result = {}
        for symbol,d in self.sides.items():
            b,a = d.get("bid"),d.get("ask")
            if b and a and b[1] is not None and a[1] is not None and 0 < b[1] <= a[1] and all(0 <= cut-v[0] <= MAX_AGE for v in (b,a)):
                result[symbol] = Book(b[1],a[1],b[0],a[0])
        return result

def ret(samples,i,s):
    if i < 1:
        return None
    a,b = samples[i-1].get(s),samples[i].get(s)
    return log(b.mid/a.mid) if a and b else None

def future_ret(samples,i,s,k):
    a,b = samples[i].get(s), samples[i+k].get(s)
    # Require uninterrupted fresh grid observations; no fills across data gaps.
    if not a or not b or any(s not in samples[j] for j in range(i,i+k+1)):
        return None
    return log(b.mid/a.mid)

def fit(xs,ys):
    n=len(xs)
    if n < 24:
        return None
    x,y=sum(xs)/n,sum(ys)/n
    vx=sum((v-x)**2 for v in xs)
    vy=sum((v-y)**2 for v in ys)
    if min(vx,vy) <= 1e-14:
        return None
    cov=sum((a-x)*(b-y) for a,b in zip(xs,ys))
    slope=cov/vx
    return (cov/sqrt(vx*vy), y-slope*x, slope,n)

def discover(samples):
    """Fit on calibration only; freeze up to three candidate relations."""
    models=[]
    for leader in SYMBOLS:
        for follower in FOLLOWERS:
            if leader==follower:
                continue
            for k in LAGS:
                pairs=[]
                simultaneous=[]
                for i in range(1,len(samples)-k):
                    x=ret(samples,i,leader)
                    y=future_ret(samples,i,follower,k)
                    same=ret(samples,i,follower)
                    if x is not None and y is not None and same is not None:
                        pairs.append((x,y)); simultaneous.append(same)
                if len(pairs)<24:
                    continue
                xs,ys=zip(*pairs)
                f=fit(xs,ys); baseline=fit(xs,simultaneous)
                if not f or not baseline or abs(f[0])<.45 or abs(f[0])<abs(baseline[0])+.10:
                    continue
                models.append(dict(leader=leader,follower=follower,lag=k,correlation=f[0],intercept=f[1],slope=f[2],n=f[3],same_bar_correlation=baseline[0]))
    models.sort(key=lambda m:(-abs(m["correlation"]),m["leader"],m["follower"],m["lag"]))
    result=[]; observed=set()
    for m in models:
        if m["follower"] not in observed:
            result.append(m); observed.add(m["follower"])
        if len(result)==3:
            break
    return result

class Trial:
    def __init__(self,calibration=40):
        self.calibration=calibration
        self.samples=[]
        self.models=[]
        self.active={}
        self.results=[]
        self.counts=Counter()
        self.predictions=Counter()

    def append(self, sample):
        self.samples.append(sample)
        i=len(self.samples)-1
        self.counts["grid_samples"]+=1
        self.counts["fresh_books"]+=len(sample)
        if len(self.samples)==self.calibration:
            self.models=discover(self.samples)
        if i<self.calibration:
            return
        for key,p in list(self.active.items()):
            q=sample.get(p["follower"])
            if q is None:
                self.results.append(dict(p,status="unresolved_gap"))
                del self.active[key]
            elif i==p["due"]:
                if p["direction"]=="LONG":
                    gross=q.bid/p["entry"]-1
                    net=(q.bid*(1-SALE_FEE)-p["entry"])/p["entry"]
                else:
                    gross=(p["entry"]-q.ask)/p["entry"]
                    net=(p["entry"]*(1-SALE_FEE)-q.ask)/p["entry"]
                self.results.append(dict(p,status="closed",gross_pct=gross*100,net_pct=net*100))
                del self.active[key]
        for m in self.models:
            leader,follower=m["leader"],m["follower"]
            key=follower
            x=ret(self.samples,i,leader)
            q=sample.get(follower)
            if x is None or not q:
                continue
            pred=m["intercept"]+m["slope"]*x
            self.predictions[key]+=1
            # One paper position per follower; no retroactive or overlapping entry.
            if key in self.active:
                continue
            spread=(q.ask-q.bid)/q.mid
            if abs(pred)<=spread+SALE_FEE+BUFFER:
                self.counts["predicted_edge_below_cost_hurdle"]+=1
                continue
            direction="LONG" if pred>0 else "SHORT"
            self.active[key]=dict(leader=leader,follower=follower,direction=direction,
                opened=i,due=i+m["lag"],entry=q.ask if direction=="LONG" else q.bid,
                predicted_pct=pred*100,short_availability_verified=False)
            self.counts["paper_opens"]+=1

    def summary(self):
        closed=[p for p in self.results if p["status"]=="closed"]
        # Shorts are hypothetical, no borrow/eligibility or depth proof.
        return dict(paper_only=True,trading_enabled=False,counts=dict(self.counts),
                    calibration_samples=min(len(self.samples),self.calibration),
                    holdout_samples=max(len(self.samples)-self.calibration,0),models=self.models,
                    predictions=dict(self.predictions),closed=len(closed),
                    unresolved=len(self.results)-len(closed)+len(self.active),
                    positive=sum(p["net_pct"]>0 for p in closed),
                    mean_net_pct=sum(p["net_pct"] for p in closed)/len(closed) if closed else None,
                    trades=self.results,open_at_end=list(self.active.values()),
                    limitations="hypothetical top-of-book; sale fee 0.28%; borrow, depth, extra slippage and exchange fees unverified; calibration is not validation; no real orders")
