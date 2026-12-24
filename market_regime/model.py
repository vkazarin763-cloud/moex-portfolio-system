"""Research-only transparent market regime classifier; never an order signal."""
from datetime import datetime, timedelta, timezone
from math import isfinite, log
from statistics import median

MSK = timezone(timedelta(hours=3))
H = timedelta(hours=1)
SYMBOLS = ("SBER","GAZP","LKOH","ROSN","TATN","NVTK","GMKN","CHMF","ALRS","MOEX","YDEX","VTBR")
MIN_COVERAGE = 10
MIN_BASELINE_DAYS = 8

def valid(p):
    return type(p) in (float,int) and isfinite(p) and p>0

def expected_bar(now):
    if now.tzinfo is None:
        raise ValueError("timezone required")
    t=now.astimezone(MSK)
    if t.weekday()>4 or not 11<=t.hour<=18:
        return None
    return t.replace(hour=min(t.hour-1,17),minute=0,second=0,microsecond=0)

def last_business_day(day):
    day-=timedelta(days=1)
    while day.weekday()>4:
        day-=timedelta(days=1)
    return day

def metrics(r):
    m=median(r)
    return m, sum(x>0 for x in r)/len(r), median(abs(x-m) for x in r)

def label(move,breadth,dispersion,typical,prior_move,prior_typical):
    """Fixed conservative pilot thresholds, not fitted to trading results."""
    scale=max(typical,0.001)
    trend_floor=max(.0025,.65*scale)
    stress_floor=max(.01,2*scale)
    stress=move <= -stress_floor and breadth<=.2
    prior_stress=prior_move<=-max(.01,1.5*max(prior_typical,.001))
    if stress: return "PANIC"
    if prior_stress and move>=trend_floor and breadth>=.75: return "RECOVERY"
    if dispersion>=max(.012,2*scale): return "HIGH_VOLATILITY"
    if move>=trend_floor and breadth>=2/3: return "TREND_UP"
    if move<=-trend_floor and breadth<=1/3: return "TREND_DOWN"
    if abs(move)<=max(.0025,.5*scale) and .33<breadth<.67: return "RANGE"
    return "MIXED"

def classify(data, now):
    if now.tzinfo is None: raise ValueError("timezone required")
    now=now.astimezone(MSK)
    base={"as_of":now.isoformat(),"paper_only":True,"trading_enabled":False,
          "schema_version":1,"universe":list(SYMBOLS),"classification_valid":False}
    cut=expected_bar(now)
    if cut is None: return dict(base,regime="UNKNOWN",reason="outside_completed_main_session_hours")
    base["bar_start"]=cut.isoformat(); base["bar_end"]=(cut+H).isoformat()
    # Do not silently roll back to an old date if a current/previous hour is missing.
    pd=last_business_day(cut.date())
    close=datetime.combine(pd,datetime.min.time(),MSK).replace(hour=17)
    # Strictly limit effective observations to closed bars at decision time.
    clean={s:{t.astimezone(MSK):p for t,p in data.get(s,{}).items()
              if t.tzinfo is not None and t+H<=now and 10<=t.astimezone(MSK).hour<=17
              and t.astimezone(MSK).weekday()<5 and valid(p)} for s in SYMBOLS}
    # Consistent basket across observation and baselines; missing two inputs tolerated.
    current=[s for s,a in clean.items() if cut in a and close in a]
    base["coverage"]=len(current); base["missing"]=sorted(set(SYMBOLS)-set(current))
    if len(current)<MIN_COVERAGE:
        return dict(base,regime="UNKNOWN",reason="latest_bar_or_prior_session_missing")
    moves=[log(clean[s][cut]/clean[s][close]) for s in current]
    move,breadth,dispersion=metrics(moves)
    # Compare same cut-hour to preceding session's final main-session H1 bar.
    # No historical trade replay or tuning; just historical warm-up for indicators.
    dates=sorted({t.date() for s in current for t in clean[s] if t.date()<cut.date() and t.hour==cut.hour})
    past=[]; daily=[]
    for d in dates:
        prev=last_business_day(d)
        prev_close=datetime.combine(prev,datetime.min.time(),MSK).replace(hour=17)
        this=datetime.combine(d,datetime.min.time(),MSK).replace(hour=cut.hour)
        end=this.replace(hour=17)
        if all(this in clean[s] and prev_close in clean[s] for s in current):
            past.append(abs(median(log(clean[s][this]/clean[s][prev_close]) for s in current)))
        if all(end in clean[s] and prev_close in clean[s] for s in current):
            daily.append((d,median(log(clean[s][end]/clean[s][prev_close]) for s in current)))
    prior=next((v for d,v in daily if d==pd),None)
    prior_base=[abs(v) for d,v in daily if d<pd]
    if len(past)<MIN_BASELINE_DAYS or len(prior_base)<MIN_BASELINE_DAYS or prior is None:
        return dict(base,regime="UNKNOWN",reason="insufficient_aligned_baseline",baseline_days=len(past))
    typical=median(past); prior_typical=median(prior_base)
    regime=label(move,breadth,dispersion,typical,prior,prior_typical)
    return dict(base,classification_valid=True,regime=regime,baseline_days=len(past),
                market_move_pct=round(100*move,4),advance_share=round(breadth,4),
                dispersion_pct=round(100*dispersion,4),typical_same_hour_pct=round(100*typical,4),
                prior_session_pct=round(100*prior,4),volatility_ratio=round(abs(move)/max(typical,.001),3),
                method="median log return of 12-stock basket vs prior regular session close; not IMOEX")
