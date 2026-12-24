"""Independent, transparent segment regimes. No model fitting, orders or cross-segment substitution."""
from datetime import datetime, timedelta, timezone, date
from math import log
from statistics import median

from .model import MSK, H, SYMBOLS, valid, metrics, label, last_business_day, MIN_BASELINE_DAYS

GROUPS = {
    "equities": dict(symbols=tuple(s+"@MISX" for s in SYMBOLS), min_coverage=10,
                     scope="liquid Russian equities; not official IMOEX"),
    "metals": dict(symbols=("SVH7@RTSX","GDH7@RTSX","PTH7@RTSX","PDH7@RTSX"),
                   min_coverage=3, scope="silver, gold, platinum, palladium"),
    "energy": dict(symbols=("BRG7@RTSX","NGF7@RTSX","FFF7@RTSX"), min_coverage=3,
                   scope="Brent, US gas, European TTF; divergent markets may be MIXED"),
    "fx": dict(symbols=("CRH7@RTSX","SiH7@RTSX","EuH7@RTSX"), min_coverage=3,
               scope="foreign currency prices in RUB; UP means weaker RUB"),
}
EXPIRIES = {"SVH7@RTSX":date(2027,3,19),"GDH7@RTSX":date(2027,3,19),
            "PTH7@RTSX":date(2027,3,19),"PDH7@RTSX":date(2027,3,19),
            "BRG7@RTSX":date(2027,2,1),"NGF7@RTSX":date(2027,1,27),"FFF7@RTSX":date(2027,1,29),
            "CRH7@RTSX":date(2027,3,18),"SiH7@RTSX":date(2027,3,18),"EuH7@RTSX":date(2027,3,18)}
ALL_SYMBOLS=tuple(s for g in GROUPS.values() for s in g["symbols"])
START_HOUR=9
FINAL_START_HOUR=18


def current_cut(now):
    if now.tzinfo is None: raise ValueError("timezone required")
    t=now.astimezone(MSK)
    if t.weekday()>4 or not START_HOUR+1<=t.hour<=FINAL_START_HOUR+1:
        return None
    return t.replace(hour=t.hour-1,minute=0,second=0,microsecond=0)


def guidance(regime):
    """Research priorities only; not a validated strategy selector."""
    if regime=="TREND_UP":
        return {"bias":"LONG","watch":["Momentum LONG","ORB LONG","VWAP continuation LONG"]}
    if regime=="TREND_DOWN":
        return {"bias":"SHORT","watch":["Momentum SHORT","ORB SHORT","VWAP continuation SHORT"]}
    if regime=="RANGE":
        return {"bias":"NEUTRAL","watch":["Gap Fade","RSI reversion","VWAP mean reversion"]}
    if regime=="RECOVERY":
        return {"bias":"CAUTION_LONG","watch":["Reversal observation"],"reason":"prior session stress"}
    return {"bias":"OBSERVE","watch":[],"reason":"no directional group preference"}


def classify_group(data, name, now):
    if now.tzinfo is None: raise ValueError("timezone required")
    spec=GROUPS[name]
    symbols=spec["symbols"]
    now=now.astimezone(MSK)
    r=dict(group=name,scope=spec["scope"],universe=list(symbols),as_of=now.isoformat(),
           paper_only=True,trading_enabled=False,classification_valid=False,coverage=0,
           regime="UNKNOWN",strategy_guidance=guidance("UNKNOWN"))
    cut=current_cut(now)
    if cut is None: return dict(r,reason="outside_completed_main_session_hours")
    r.update(bar_start=cut.isoformat(),bar_end=(cut+H).isoformat())
    near_expiry={s for s in symbols if s in EXPIRIES and (EXPIRIES[s]-cut.date()).days<=7}
    pd=last_business_day(cut.date())
    ref=datetime.combine(pd,datetime.min.time(),MSK).replace(hour=FINAL_START_HOUR)
    clean={s:{t.astimezone(MSK):p for t,p in data.get(s,{}).items()
              if t.tzinfo is not None and t+H<=now and START_HOUR<=t.astimezone(MSK).hour<=FINAL_START_HOUR
              and t.astimezone(MSK).weekday()<5 and valid(p)}
           for s in symbols if s not in near_expiry}
    current=[s for s,a in clean.items() if cut in a and ref in a]
    r.update(coverage=len(current),missing=sorted(set(symbols)-set(current)),near_expiry=sorted(near_expiry))
    if len(current)<spec["min_coverage"]:
        return dict(r,reason="near_expiry_or_current_previous_bar_missing")
    moves=[log(clean[s][cut]/clean[s][ref]) for s in current]
    move,breadth,dispersion=metrics(moves)
    dates=sorted({t.date() for s in current for t in clean[s] if t.date()<cut.date() and t.hour==cut.hour})
    past=[]; daily=[]
    for d in dates:
        prev=last_business_day(d)
        prev_close=datetime.combine(prev,datetime.min.time(),MSK).replace(hour=FINAL_START_HOUR)
        this=datetime.combine(d,datetime.min.time(),MSK).replace(hour=cut.hour)
        end=this.replace(hour=FINAL_START_HOUR)
        if all(this in clean[s] and prev_close in clean[s] for s in current):
            past.append(abs(median(log(clean[s][this]/clean[s][prev_close]) for s in current)))
        if all(end in clean[s] and prev_close in clean[s] for s in current):
            daily.append((d,median(log(clean[s][end]/clean[s][prev_close]) for s in current)))
    prior=next((v for d,v in daily if d==pd),None)
    prior_base=[abs(v) for d,v in daily if d<pd]
    if len(past)<MIN_BASELINE_DAYS or len(prior_base)<MIN_BASELINE_DAYS or prior is None:
        return dict(r,reason="insufficient_aligned_baseline",baseline_days=len(past))
    typical=median(past)
    regime=label(move,breadth,dispersion,typical,prior,median(prior_base))
    return dict(r,classification_valid=True,regime=regime,baseline_days=len(past),
                market_move_pct=round(100*move,4),advance_share=round(breadth,4),
                dispersion_pct=round(100*dispersion,4),typical_same_hour_pct=round(100*typical,4),
                prior_session_pct=round(100*prior,4),volatility_ratio=round(abs(move)/max(typical,.001),3),
                strategy_guidance=guidance(regime),
                moves_pct={s:round(100*v,4) for s,v in zip(current,moves)})


def classify_all(data,now):
    groups={name:classify_group(data,name,now) for name in GROUPS}
    return dict(schema_version=2,paper_only=True,trading_enabled=False,automatic_switching=False,
                as_of=now.astimezone(MSK).isoformat(),groups=groups,
                valid_groups=sum(x["classification_valid"] for x in groups.values()),
                note="Independent group observations; fixed thresholds; no validated trading edge or automatic switching.")
