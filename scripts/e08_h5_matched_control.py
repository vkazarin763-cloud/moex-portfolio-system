#!/usr/bin/env python3
"""E08 flat-continuation H5 matched-control audit. Research only."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.price_prediction_engine import load_data
    from scripts.close_location_persistence_e08 import detect_events, fit_buckets, bucket_for, val
except ModuleNotFoundError:
    from price_prediction_engine import load_data
    from close_location_persistence_e08 import detect_events, fit_buckets, bucket_for, val

H=5
COSTS=(10,20,30)
MAX_DATE_DISTANCE=60
MAX_MATCH_DISTANCE=3.0
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}
FEATURES=("cum3","vol20","market_trend20","market_vol20")

def mean(xs): return statistics.fmean(xs) if xs else None
def std(xs):
    return statistics.pstdev(xs) if len(xs)>1 else 0.0

def market_features(histories):
    by_date=defaultdict(list)
    for rows in histories.values():
        for i in range(1,len(rows)):
            p,c=val(rows[i-1],"close"),val(rows[i],"close")
            if p and c and p>0:
                by_date[rows[i]["date"]].append(c/p-1)
    dates=sorted(by_date)
    proxy={d:statistics.median(by_date[d]) for d in dates if len(by_date[d])>=10}
    out={}
    for i,d in enumerate(dates):
        eligible=[x for x in dates[:i+1] if x in proxy]
        if len(eligible)<20: continue
        tail=[proxy[x] for x in eligible[-20:]]
        trend=math.prod(1+x for x in tail)-1
        out[d]={"market_trend20":trend,"market_vol20":std(tail)}
    return out

def make_rows(histories,events,thresholds):
    event_keys={(e["symbol"],e["index"]) for e in events}
    market=market_features(histories)
    out={}
    for sym,rows in histories.items():
        items=[]
        for i,row in enumerate(rows):
            if i<20: continue
            c0,c3=val(rows[i],"close"),val(rows[i-3],"close")
            if not c0 or not c3 or c3<=0: continue
            daily=[]
            good=True
            for j in range(i-19,i+1):
                a,b=val(rows[j-1],"close"),val(rows[j],"close")
                if not a or not b or a<=0: good=False; break
                daily.append(b/a-1)
            mf=market.get(row["date"])
            if not good or mf is None: continue
            cum3=c0/c3-1
            if bucket_for(cum3,thresholds)!="flat": continue
            items.append({"symbol":sym,"index":i,"signal_date":row["date"],
                "cum3":cum3,"vol20":std(daily),
                "market_trend20":mf["market_trend20"],
                "market_vol20":mf["market_vol20"],
                "is_event":(sym,i) in event_keys})
        out[sym]=items
    return out

def scales(rows):
    train=[r for rs in rows.values() for r in rs if r["signal_date"]<="2024-12-31"]
    result={}
    for f in FEATURES:
        s=std([r[f] for r in train])
        result[f]=s if s>1e-12 else 1.0
    return result,len(train)

def distance(a,b,scale):
    return math.sqrt(sum(((a[f]-b[f])/scale[f])**2 for f in FEATURES))

def build_treatments(histories,events,thresholds):
    by=defaultdict(list)
    for e in events: by[e["symbol"]].append(e)
    out=[]
    for sym,es in by.items():
        rows=histories[sym]; next_free=0
        for e in sorted(es,key=lambda x:x["index"]):
            i=e["index"]
            if i<next_free or i+H>=len(rows): continue
            if bucket_for(e["cumulative_return"],thresholds)!="flat": continue
            entry,exitp=val(rows[i+1],"open"),val(rows[i+H],"close")
            if not entry or not exitp or entry<=0: continue
            out.append({"symbol":sym,"index":i,"signal_date":e["signal_date"],
                "direction":e["clv_sign"],"gross_return":(exitp/entry-1)*e["clv_sign"]})
            next_free=i+H
    return out

def period_for(d):
    for name,(start,end) in PERIODS.items():
        if d>=start and (end is None or d<=end): return name
    return None

def match_pairs(histories,treatments,control_rows,scale):
    pairs=[]; used=defaultdict(set); used_control_indices=defaultdict(set)
    # Chronological treatment order; deterministic tie-breaks.
    for t in sorted(treatments,key=lambda x:(x["signal_date"],x["symbol"])):
        period=period_for(t["signal_date"])
        if period is None: continue
        rows=histories[t["symbol"]]
        if t["index"]+H>=len(rows) or (PERIODS[period][1] and rows[t["index"]+H]["date"]>PERIODS[period][1]): continue
        tf=next((x for x in control_rows[t["symbol"]] if x["index"]==t["index"]),None)
        if tf is None: continue
        candidates=[]
        for c in control_rows[t["symbol"]]:
            ci=c["index"]
            if c["is_event"] or ci in used[t["symbol"]]: continue
            if abs(ci-t["index"])>MAX_DATE_DISTANCE: continue
            if ci+H>=len(rows): continue
            if PERIODS[period][1] and rows[ci+H]["date"]>PERIODS[period][1]: continue
            # Keep controls in the same chronological split and avoid overlapping control outcomes.
            if period_for(c["signal_date"])!=period or any(abs(ci-used_i)<H for used_i in used_control_indices[t["symbol"]]): continue
            d=distance(tf,c,scale)
            if d<=MAX_MATCH_DISTANCE:
                candidates.append((d,abs(ci-t["index"]),ci,c))
        if not candidates: continue
        d,_,ci,c=min(candidates,key=lambda x:(x[0],x[1],x[2]))
        entry,exitp=val(rows[ci+1],"open"),val(rows[ci+H],"close")
        if not entry or not exitp or entry<=0: continue
        control_return=(exitp/entry-1)*t["direction"]
        used[t["symbol"]].add(ci); used_control_indices[t["symbol"]].add(ci)
        pairs.append({"symbol":t["symbol"],"period":period,"treatment_date":t["signal_date"],
            "control_date":c["signal_date"],"direction":"LONG" if t["direction"]>0 else "SHORT",
            "match_distance":d,"treatment_gross":t["gross_return"],
            "control_gross":control_return,"difference_gross":t["gross_return"]-control_return})
    return pairs

def summary(pairs,cost):
    tv=[p["treatment_gross"]*10000-cost for p in pairs]
    cv=[p["control_gross"]*10000-cost for p in pairs]
    dv=[p["difference_gross"]*10000 for p in pairs]
    by=defaultdict(list)
    for p,d in zip(pairs,dv): by[p["symbol"]].append(d)
    eligible=[x for x in by.values() if len(x)>=2]
    return {"matched_pairs":len(pairs),
        "treatment_mean_net_bps":mean(tv),"treatment_median_net_bps":statistics.median(tv) if tv else None,
        "control_mean_net_bps":mean(cv),"control_median_net_bps":statistics.median(cv) if cv else None,
        "paired_incremental_mean_bps":mean(dv),"paired_incremental_median_bps":statistics.median(dv) if dv else None,
        "positive_pair_difference_pct":100*sum(x>0 for x in dv)/len(dv) if dv else None,
        "symbols_with_2plus_pairs":len(eligible),
        "symbols_positive_incremental":sum(mean(x)>0 for x in eligible),
        "top5_positive_differences_share_pct":(
            sum(sorted((x for x in dv if x>0),reverse=True)[:5])/sum(x for x in dv if x>0)*100
            if any(x>0 for x in dv) else None)}

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    events=detect_events(histories); thresholds=fit_buckets(events)
    controls=make_rows(histories,events,thresholds)
    scale,n_train_features=scales(controls)
    treatments=build_treatments(histories,events,thresholds)
    pairs=match_pairs(histories,treatments,controls,scale)
    results={}
    for period in PERIODS:
        ps=[p for p in pairs if p["period"]==period]
        results[period]={str(c):summary(ps,c) for c in COSTS}
    report={"run_date":date.today().isoformat(),"module":"E08 flat-continuation H5 matched-control audit v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,"last_candle_date":max((r["date"] for rs in histories.values() for r in rs),default=None),
        "event_thresholds":thresholds,"treatment":"Frozen E08 flat-bucket continuation H5; three consecutive CLV >= +0.50 or <= -0.50; direction follows CLV sign.",
        "control_definition":"Same instrument, same train-defined flat cumulative-return bucket, no E08 persistence event; nearest eligible window within 60 instrument sessions on standardized three-session return, trailing 20-session volatility, market-proxy 20-session trend and volatility.",
        "matching":"One-to-one without replacement; chronological greedy matching; same period; control outcomes non-overlapping; feature scales fitted on training observations only; maximum Euclidean distance 3.0; no outcome used in matching.",
        "execution":"Signal close; next instrument-session open entry; close after five instrument sessions; identical assumed round-trip costs 10/20/30 bps; no same-day opening fill.",
        "feature_scale_training_rows":n_train_features,"feature_scales":scale,
        "candidate_treatments":len(treatments),"matched_pairs_total":len(pairs),
        "results_by_period":results,"pair_details":pairs,
        "data_quality":{"symbols_loaded":len(histories),"unmapped_calendar_dates":cal.get("unmapped_calendar_dates",0),
            "calendar_coverage_complete":bool(cal.get("coverage_complete",False))},
        "limitations":["Matching is observational, not causal; unobserved confounders remain.",
            "Small matched samples may be insufficient, especially in validation and partial test.",
            "Market proxy is median return among available symbols with at least 10 observations, not the official MOEX index.",
            "Daily OHLC cannot model opening-auction liquidity or exact fills; flat costs are assumptions.",
            "2025/2026 were previously inspected during research; 2026 is partial, so neither is a blind holdout.",
            "Calendar mapping incomplete; survivorship, corporate actions, borrow, financing, taxes and market impact not fully modelled.",
            "Trade expectancy is not portfolio CAGR; no allocation or concurrency model."],
        "decision":"matched-control diagnostic only; candidate remains unapproved unless incremental returns and breadth are stable in a genuinely untouched future holdout"}
    out_dir.mkdir(parents=True,exist_ok=True)
    target=out_dir/"e08_h5_matched_control_report.json"
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"candidate_treatments":len(treatments),"matched_pairs":len(pairs),
        "results":results,"report":str(target)},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",type=Path,default=Path("reports/multi_timeframe_candles"))
    p.add_argument("--calendar",type=Path,default=Path("reports/moex_stock_calendar.json"))
    p.add_argument("--out-dir",type=Path,default=Path("reports/research"))
    a=p.parse_args(); run(a.data_dir,a.calendar,a.out_dir)
if __name__=="__main__": main()
