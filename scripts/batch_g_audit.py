#!/usr/bin/env python3
"""Batch G post-shock price-response first-screen audit. Research only."""
from __future__ import annotations
import argparse,json,math,statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.price_prediction_engine import load_data
except ModuleNotFoundError:
    from price_prediction_engine import load_data

TRAIN_END="2024-12-31"
SPLITS={"train":("0000-01-01","2024-12-31"),"validation_2025":("2025-01-01","2025-12-31"),"test_2026_partial":("2026-01-01",None)}
HORIZONS=(1,3,5,10)
COSTS=(10,20,30)

def qtile(xs,q):
    a=sorted(float(x) for x in xs if math.isfinite(float(x)))
    if not a: raise ValueError("empty threshold sample")
    p=(len(a)-1)*q; lo=int(p); hi=math.ceil(p)
    return a[lo] if lo==hi else a[lo]*(hi-p)+a[hi]*(p-lo)
def mean(xs): return statistics.fmean(xs) if xs else None
def median(xs): return statistics.median(xs) if xs else None
def period(d):
    for name,(start,end) in SPLITS.items():
        if d>=start and (end is None or d<=end): return name
    return None

def true_range(row,prev_close):
    h,l,c=float(row["high"]),float(row["low"]),float(prev_close)
    return max(h-l,abs(h-c),abs(l-c))

def build_events(histories):
    shocks=[]; train_shock_returns=[]
    for sym,rows in histories.items():
        for i in range(20,len(rows)-4):
            prev=float(rows[i-1]["close"]); close=float(rows[i]["close"])
            if prev<=0 or close<=0: continue
            ret=close/prev-1
            if rows[i]["date"]<=TRAIN_END: train_shock_returns.append(ret)
            shocks.append((sym,rows,i,ret))
    q10=qtile([x for x in train_shock_returns if x<0],.10)
    # ATR20 strictly before shock day.
    raw=[]
    for sym,rows,i,ret in shocks:
        if ret>q10: continue
        shock_close=float(rows[i]["close"]); prev_close=float(rows[i-1]["close"])
        loss=prev_close-shock_close
        if loss<=0: continue
        post=rows[i+1:i+4]
        if len(post)!=3: continue
        recovery=(float(post[-1]["close"])-shock_close)/loss
        up_steps=sum(float(post[j]["close"])>float(([rows[i]]+post)[j]["close"]) for j in range(3))
        atr_rows=[]
        for j in range(i-20,i):
            atr_rows.append(true_range(rows[j],float(rows[j-1]["close"])))
        atr20=mean(atr_rows)
        post_tr=[true_range(post[j],float(([rows[i]]+post)[j]["close"])) for j in range(3)]
        range_ratio=mean(post_tr)/atr20 if atr20 and atr20>0 else None
        max_high=max(float(x["high"]) for x in post)
        retracement=(max_high-shock_close)/loss
        r1=float(post[0]["close"])/float(rows[i]["close"])-1
        r3=float(post[2]["close"])/float(post[1]["close"])-1
        cumulative_recovery=(float(post[-1]["close"])/float(rows[i]["close"])-1)\n        rebound_change=(r3-r1)/abs(r1) if r1>1e-12 and cumulative_recovery>0 else None
        raw.append({"symbol":sym,"rows":rows,"shock_i":i,"shock_date":rows[i]["date"],
          "signal_i":i+3,"signal_date":post[-1]["date"],"recovery":recovery,"up_steps":up_steps,
          "range_ratio":range_ratio,"retracement":retracement,"rebound_change":rebound_change,
          "shock_return":ret,"pre_atr20_pct":atr20/prev_close if prev_close else None,
          "shock_magnitude":abs(ret)})
    train=[x for x in raw if x["shock_date"]<=TRAIN_END and x["signal_date"]<=TRAIN_END]
    thresholds={
      "downside_shock_q10":q10,
      "G01_recovery_q33":qtile([x["recovery"] for x in train],1/3),
      "G01_recovery_q67":qtile([x["recovery"] for x in train],2/3),
      "G03_range_ratio_q20":qtile([x["range_ratio"] for x in train if x["range_ratio"] is not None],.20),
      "G03_range_ratio_q80":qtile([x["range_ratio"] for x in train if x["range_ratio"] is not None],.80),
      "G04_retracement_q33":qtile([x["retracement"] for x in train],1/3),
      "G04_retracement_q67":qtile([x["retracement"] for x in train],2/3),
      "G05_rebound_change_q33":qtile([x["rebound_change"] for x in train if x["rebound_change"] is not None],1/3),
      "G05_rebound_change_q67":qtile([x["rebound_change"] for x in train if x["rebound_change"] is not None],2/3),
    }
    events=defaultdict(list)
    for x in raw:
        i=x["signal_i"]
        if i+1>=len(x["rows"]): continue
        if period(x["signal_date"]) is None: continue
        def add(key,direction,feature): events[key].append({**x,"direction":direction,"feature":feature})
        if x["recovery"]>=thresholds["G01_recovery_q67"]: add("G01_recovery_fast_LONG",1,x["recovery"])
        elif x["recovery"]<=thresholds["G01_recovery_q33"]: add("G01_recovery_slow_SHORT",-1,x["recovery"])
        if x["up_steps"]>=2: add("G02_close_sequence_LONG",1,x["up_steps"])
        elif x["up_steps"]<=1: add("G02_close_sequence_SHORT",-1,x["up_steps"])
        if x["range_ratio"] is not None:
            if x["range_ratio"]<=thresholds["G03_range_ratio_q20"]: add("G03_range_contraction_SHORT",-1,x["range_ratio"])
            elif x["range_ratio"]>=thresholds["G03_range_ratio_q80"]: add("G03_range_expansion_LONG",1,x["range_ratio"])
        if x["retracement"]<=thresholds["G04_retracement_q33"]: add("G04_failed_bounce_SHORT",-1,x["retracement"])
        elif x["retracement"]>=thresholds["G04_retracement_q67"]: add("G04_strong_bounce_LONG",1,x["retracement"])
        if x["rebound_change"] is not None:
            if x["rebound_change"]<=thresholds["G05_rebound_change_q33"]: add("G05_rebound_deceleration_SHORT",-1,x["rebound_change"])
            elif x["rebound_change"]>=thresholds["G05_rebound_change_q67"]: add("G05_rebound_acceleration_LONG",1,x["rebound_change"])
    return events,thresholds,len(raw)

def make_trades(events,histories,h):
    trades=[]
    for key,items in events.items():
        bysym=defaultdict(list)
        for e in items: bysym[e["symbol"]].append(e)
        for sym,evs in bysym.items():
            rows=histories[sym]; next_free=0
            for e in sorted(evs,key=lambda x:x["signal_i"]):
                i=e["signal_i"]; entry_i=i+1; exit_i=i+h
                if i<next_free or exit_i>=len(rows): continue
                entry=float(rows[entry_i]["open"]); exitp=float(rows[exit_i]["close"])
                if entry<=0: continue
                exit_date=rows[exit_i]["date"]
                if period(e["signal_date"])!=period(exit_date): continue
                gross=(exitp/entry-1)*e["direction"]*10000
                trades.append({"hypothesis":key,"symbol":sym,"signal_date":e["signal_date"],"exit_date":exit_date,
                  "gross_bps":gross,"direction":e["direction"],"feature":e["feature"],"shock_date":e["shock_date"]})
                next_free=exit_i+1
    return trades

def stats(trades,cost):
    vals=[t["gross_bps"]-cost for t in trades]
    if not vals:return {"n":0,"mean_net_bps":None,"median_net_bps":None,"win_rate_pct":None,"profit_factor":None}
    wins=[v for v in vals if v>0]; losses=[v for v in vals if v<0]
    by=defaultdict(list)
    for t,v in zip(trades,vals): by[t["symbol"]].append(v)
    eligible=[v for v in by.values() if len(v)>=3]
    positive=[max(v,0) for v in vals]
    return {"n":len(vals),"mean_net_bps":mean(vals),"median_net_bps":median(vals),
      "win_rate_pct":100*sum(v>0 for v in vals)/len(vals),
      "profit_factor":sum(wins)/abs(sum(losses)) if losses else None,
      "symbol_breadth_min3":{"eligible":len(eligible),"positive":sum(mean(v)>0 for v in eligible)},
      "top5_positive_trade_share_pct":100*sum(sorted(positive,reverse=True)[:5])/sum(positive) if sum(positive)>0 else None}

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage.update({"calendar_coverage_complete":bool(cal.get("coverage_complete",False)),
      "unmapped_calendar_dates":cal.get("unmapped_calendar_dates",0)})
    events,thresholds,shock_windows=build_events(histories)
    result={}
    for h in HORIZONS:
        trades=make_trades(events,histories,h)
        for name,(start,end) in SPLITS.items():
            selected=[t for t in trades if t["signal_date"]>=start and (end is None or t["exit_date"]<=end)]
            result.setdefault(name,{})[str(h)]={}
            for key in events:
                cell=[t for t in selected if t["hypothesis"]==key]
                result[name][str(h)][key]={str(c):stats(cell,c) for c in COSTS}
    last=max(r["date"] for rows in histories.values() for r in rows)
    report={"run_date":date.today().isoformat(),"module":"Batch G post-shock price response first screen",
      "research_only":True,"live_trading":False,"broker_access":False,
      "data_source":"persisted daily OHLCV snapshot; no candle download","universe":coverage,
      "last_candle_date":last,"thresholds_train_only":thresholds,"eligible_shock_windows":shock_windows,
      "observation":"Downside shock threshold fitted on train returns; each feature uses the following three completed instrument sessions; signal at third close; next open entry.",
      "execution":"Non-overlapping per symbol and hypothesis/horizon; exits crossing split boundary purged.",
      "costs_round_trip_bps":list(COSTS),"horizons_sessions":list(HORIZONS),"results":result,
      "event_counts":{k:len(v) for k,v in events.items()},
      "limitations":["2025 and partial 2026 were inspected in previous research; not blind holdouts.",
        "This is a first screen without matched controls; positive cells require a separate frozen matched-control audit.",
        "Flat costs are assumptions; spread, slippage, short borrow, financing, dividends, corporate actions, taxes and market impact are not fully modelled.",
        "39-stock universe may have survivorship bias; calendar coverage incomplete; futures excluded.",
        "Trade-level expectancy is not portfolio CAGR; no allocation/concurrency model."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"batch_g_audit_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    lines=["# Batch G — Post-Shock Price Response Audit","",f"Last candle: {last}  ",f"Eligible shock windows: {shock_windows}  ",
      f"Downside shock threshold (train q10): {thresholds['downside_shock_q10']:.4%}","","Mean net bps / sample size at 30 bps costs. Each cell is mean (n).",""]
    for pname in SPLITS:
        lines += [f"## {pname}",""]
        for h in HORIZONS:
            lines += [f"### H{h}","| Hypothesis | Mean net bps (n) | Median net bps | Win % | PF | Breadth + / eligible | Top-5 positive share |","|---|---:|---:|---:|---:|---:|---:|"]
            for key in events:
                s=result[pname][str(h)][key]["30"]
                fmt=lambda x:"n/a" if x is None else f"{x:.1f}"
                b=s.get("symbol_breadth_min3",{})
                lines.append(f"| {key} | {fmt(s['mean_net_bps'])} ({s['n']}) | {fmt(s['median_net_bps'])} | {fmt(s['win_rate_pct'])} | {fmt(s['profit_factor'])} | {b.get('positive',0)}/{b.get('eligible',0)} | {fmt(s.get('top5_positive_trade_share_pct'))}% |")
            lines.append("")
    lines += ["## Cost stress — mean net bps","","| Period | Horizon | Hypothesis | 10 bps | 20 bps | 30 bps |","|---|---:|---|---:|---:|---:|"]
    for pname in SPLITS:
        for h in HORIZONS:
            for key in events:
                vals=[result[pname][str(h)][key][str(c)]["mean_net_bps"] for c in COSTS]
                lines.append(f"| {pname} | H{h} | {key} | "+" | ".join("n/a" if x is None else f"{x:.1f}" for x in vals[:3])+" |")
    lines += ["","## Limitations",""]+["- "+x for x in report["limitations"]]
    (out_dir/"BATCH_G_AUDIT_BASELINE.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"thresholds":thresholds,"eligible_shock_windows":shock_windows,
      "event_counts":report["event_counts"],"last_candle_date":last},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports/research")
    a=p.parse_args()
    run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__":main()
