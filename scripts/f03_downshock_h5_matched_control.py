#!/usr/bin/env python3
"""Frozen F03 downside-shock SHORT H5 matched-control audit; research only."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.price_prediction_engine import load_data
except ModuleNotFoundError:
    from price_prediction_engine import load_data

H=5
COSTS=(10,20,30,50)
MAX_DATE_DISTANCE=60
MAX_MATCH_DISTANCE=3.0
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}
FEATURES=("semivar_ratio","daily_return","vol20","market_trend20","market_vol20")

def mean(xs): return statistics.fmean(xs) if xs else None
def median(xs): return statistics.median(xs) if xs else None
def pstdev(xs): return statistics.pstdev(xs) if len(xs)>1 else 0.0

def qtile(xs,q):
    a=sorted(float(x) for x in xs if math.isfinite(float(x)))
    if not a: raise ValueError("empty threshold sample")
    p=(len(a)-1)*q; lo=int(p); hi=math.ceil(p)
    return a[lo] if lo==hi else a[lo]*(hi-p)+a[hi]*(p-lo)

def period_for(d):
    for name,(start,end) in PERIODS.items():
        if d>=start and (end is None or d<=end): return name
    return None

def build_market(histories):
    bydate=defaultdict(list)
    for rows in histories.values():
        for i in range(1,len(rows)):
            p,c=float(rows[i-1]["close"]),float(rows[i]["close"])
            if p>0 and c>0: bydate[rows[i]["date"]].append(c/p-1)
    proxy={d:statistics.median(v) for d,v in bydate.items() if len(v)>=10}
    dates=sorted(proxy); features={}
    for i,d in enumerate(dates):
        if i<20: continue
        tail=[proxy[x] for x in dates[i-19:i+1]]
        features[d]={"market_trend20":math.prod(1+x for x in tail)-1,
                      "market_vol20":pstdev(tail)}
    return proxy,features

def build_panel(histories,market_features):
    panel={}; train_semis=[]; train_returns=[]
    for sym,rows in histories.items():
        out=[]
        for i in range(20,len(rows)-1):
            d=rows[i]["date"]; mf=market_features.get(d)
            if mf is None: continue
            returns=[]
            valid=True
            for j in range(i-19,i+1):
                a,b=float(rows[j-1]["close"]),float(rows[j]["close"])
                if a<=0 or b<=0: valid=False; break
                returns.append(b/a-1)
            if not valid: continue
            down=sum(x*x for x in returns if x<0)/20
            up=sum(x*x for x in returns if x>0)/20
            ratio=down/(up+1e-12)
            dayret=returns[-1]
            row={"symbol":sym,"index":i,"signal_date":d,"semivar_ratio":ratio,
                 "daily_return":dayret,"vol20":pstdev(returns),**mf}
            out.append(row)
            if d<="2024-12-31":
                train_semis.append(ratio); train_returns.append(dayret)
        panel[sym]=out
    thresholds={"semivar_q80":qtile(train_semis,.80),"downshock_q10":qtile(train_returns,.10)}
    return panel,thresholds

def scale_features(panel):
    train=[r for rows in panel.values() for r in rows if r["signal_date"]<="2024-12-31"]
    scales={}
    for f in FEATURES:
        s=pstdev([r[f] for r in train])
        scales[f]=s if s>1e-12 else 1.0
    return scales,len(train)

def distance(a,b,scales):
    return math.sqrt(sum(((a[f]-b[f])/scales[f])**2 for f in FEATURES))

def build_treatments(panel,thresholds,histories):
    out=[]
    for sym,features in panel.items():
        byidx={r["index"]:r for r in features}; next_free=0
        for r in features:
            i=r["index"]
            if i<next_free: continue
            if r["semivar_ratio"]<thresholds["semivar_q80"] or r["daily_return"]>thresholds["downshock_q10"]: continue
            rows=histories[sym]
            if i+H>=len(rows): continue
            if period_for(r["signal_date"]) is None: continue
            if period_for(rows[i+H]["date"])!=period_for(r["signal_date"]): continue
            entry,exitp=float(rows[i+1]["open"]),float(rows[i+H]["close"])
            if entry<=0: continue
            out.append({**r,"gross_return":(entry-exitp)/entry})
            next_free=i+H
    return out

def match_controls(treatments,panel,histories,scales,thresholds):
    pairs=[]; used_controls=defaultdict(set); control_next_free=defaultdict(int)
    # Controls share the high-imbalance state but do not cross the train-fitted downside-shock threshold.
    for t in sorted(treatments,key=lambda x:(x["signal_date"],x["symbol"])):
        sym=t["symbol"]; period=period_for(t["signal_date"]); rows=histories[sym]
        candidates=[]
        for c in panel[sym]:
            ci=c["index"]
            if ci==t["index"] or ci in used_controls[sym]: continue
            if c["semivar_ratio"]<thresholds["semivar_q80"] or c["daily_return"]<=thresholds["downshock_q10"]: continue
            if period_for(c["signal_date"])!=period: continue
            if abs(ci-t["index"])>MAX_DATE_DISTANCE or ci<control_next_free[sym]: continue
            if ci+H>=len(rows) or period_for(rows[ci+H]["date"])!=period: continue
            d=distance(t,c,scales)
            if d<=MAX_MATCH_DISTANCE: candidates.append((d,abs(ci-t["index"]),ci,c))
        if not candidates: continue
        d,_,ci,c=min(candidates,key=lambda x:(x[0],x[1],x[2]))
        entry,exitp=float(rows[ci+1]["open"]),float(rows[ci+H]["close"])
        if entry<=0: continue
        control_gross=(entry-exitp)/entry
        pairs.append({"symbol":sym,"period":period,"treatment_date":t["signal_date"],
            "control_date":c["signal_date"],"match_distance":d,
            "treatment_gross":t["gross_return"],"control_gross":control_gross,
            "difference_gross":t["gross_return"]-control_gross})
        used_controls[sym].add(ci); control_next_free[sym]=ci+H
    return pairs

def summarise(pairs,cost):
    treatment=[p["treatment_gross"]*10000-cost for p in pairs]
    control=[p["control_gross"]*10000-cost for p in pairs]
    diff=[p["difference_gross"]*10000 for p in pairs]
    by=defaultdict(list)
    for p,x in zip(pairs,diff): by[p["symbol"]].append(x)
    eligible=[v for v in by.values() if len(v)>=2]
    return {"matched_pairs":len(pairs),
        "treatment_mean_net_bps":mean(treatment),"treatment_median_net_bps":median(treatment),
        "control_mean_net_bps":mean(control),"control_median_net_bps":median(control),
        "paired_incremental_mean_bps":mean(diff),"paired_incremental_median_bps":median(diff),
        "positive_pair_difference_pct":100*sum(x>0 for x in diff)/len(diff) if diff else None,
        "symbols_with_2plus_pairs":len(eligible),
        "symbols_positive_incremental":sum(mean(v)>0 for v in eligible),
        "mean_match_distance":mean([p["match_distance"] for p in pairs])}

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage.update({"calendar_coverage_complete":bool(cal.get("coverage_complete",False)),
                     "unmapped_calendar_dates":cal.get("unmapped_calendar_dates",0)})
    proxy,mf=build_market(histories)
    panel,thresholds=build_panel(histories,mf)
    scales,n_train=scale_features(panel)
    treatments=build_treatments(panel,thresholds,histories)
    pairs=match_controls(treatments,panel,histories,scales,thresholds)
    results={}
    for period in PERIODS:
        ps=[p for p in pairs if p["period"]==period]
        results[period]={str(c):summarise(ps,c) for c in COSTS}
    last=max((r["date"] for rows in histories.values() for r in rows),default=None)
    report={"run_date":date.today().isoformat(),"module":"F03 downside-shock SHORT H5 matched-control audit v1",
      "read_only":True,"live_trading":False,"broker_access":False,
      "data_source":"existing persisted daily OHLCV snapshot; no candle download",
      "universe":coverage,"last_candle_date":last,
      "market_proxy":"median daily return across >=10 available equities; not official MOEX index",
      "thresholds_train_only":thresholds,"training_feature_rows_for_scaling":n_train,
      "treatment_definition":"Trailing 20-session downside/upside semivariance ratio >= training q80 AND event-day return <= pooled training q10; SHORT at next open, exit close after H5 sessions.",
      "control_definition":"Same instrument and period; semivariance ratio >= same training q80 but event-day return above the training downside q10; nearest one-to-one control within 60 instrument sessions, matched on semivariance ratio, daily return, trailing 20-session volatility, market 20-session trend and volatility.",
      "matching":"Greedy chronological one-to-one without replacement; controls' H5 outcomes non-overlapping per symbol; same period and exit date within period; train-only feature scales; maximum Euclidean distance 3.0; outcomes never used in matching.",
      "execution":"Signal close; next instrument-session open entry; close after five instrument sessions; both treatment and control evaluated SHORT; round-trip costs split equally conceptually and subtracted equally from both legs.",
      "costs_round_trip_bps":list(COSTS),"treatment_events_before_matching":len(treatments),
      "matched_results":results,"matched_pair_counts":{p:len([x for x in pairs if x["period"]==p]) for p in PERIODS},
      "unmatched_treatment_events":len(treatments)-len(pairs),
      "match_coverage_pct":100*len(pairs)/len(treatments) if treatments else None,
      "limitations":["2025 and partial 2026 were inspected in earlier research; 2026 is not a blind holdout.",
       "Control definition deliberately conditions on high semivariance imbalance and compares the additional downside-shock threshold; observational matching is not causal.",
       "Flat cost assumptions; actual spread, slippage, short borrow, financing, taxes, dividends, corporate actions and market impact not fully modelled.",
       "39-stock universe may have survivorship bias; calendar coverage incomplete; futures excluded.",
       "Trade expectancy is not portfolio CAGR; no allocation/concurrency model, no live orders or broker access."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"f03_downshock_h5_matched_control.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    lines=["# F03 Downside-Shock SHORT H5 — Matched-Control Audit","",
      f"Workflow output date: {report['run_date']}  ",f"Last candle: {last}  ",
      f"Treatment events: {len(treatments)}; matched pairs: {len(pairs)}; coverage: {report['match_coverage_pct']:.1f}% if available".replace("None","n/a"),"",
      "Both treatment and control are SHORT H5. Controls have the same high semivariance-imbalance condition but do not cross the train-fitted downside-shock threshold. All thresholds/scales are training-only. 30 bps is the primary cost assumption; 10/20/50 bps are stress checks.","",
      "| Period | Pairs | Treatment net mean | Control net mean | Incremental mean | Incremental median | Positive pairs |","|---|---:|---:|---:|---:|---:|---:|"]
    for period,vals in results.items():
        s=vals["30"]
        def fmt(x): return "n/a" if x is None else f"{x:.1f}"
        lines.append(f"| {period} | {s['matched_pairs']} | {fmt(s['treatment_mean_net_bps'])} bps | {fmt(s['control_mean_net_bps'])} bps | {fmt(s['paired_incremental_mean_bps'])} bps | {fmt(s['paired_incremental_median_bps'])} bps | {fmt(s['positive_pair_difference_pct'])}% |")
    lines+=["","## Cost stress (paired incremental mean, bps)","","| Period | 10 bps | 20 bps | 30 bps | 50 bps |","|---|---:|---:|---:|---:|"]
    for period,vals in results.items():
        lines.append("| "+period+" | "+" | ".join("n/a" if vals[str(c)]["paired_incremental_mean_bps"] is None else f"{vals[str(c)]['paired_incremental_mean_bps']:.1f}" for c in COSTS)+" |")
    lines+=["","## Interpretation","",
      "The key comparison is paired incremental mean: treatment minus matched control. Positive treatment P&L alone is insufficient if comparable non-event windows perform similarly.",
      "This is an observational matched audit, not causal proof. A positive result would remain a frozen research candidate requiring a genuinely future holdout and realistic short execution costs. No strategy is automatically promoted.","",
      "## Limitations",""]+["- "+x for x in report["limitations"]]
    (out_dir/"F03_DOWNSHOCK_H5_MATCHED_CONTROL_BASELINE.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"thresholds":thresholds,"treatments":len(treatments),"matched":len(pairs),"coverage_pct":report["match_coverage_pct"],"results":results},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports/research")
    a=p.parse_args()
    run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__": main()
