#!/usr/bin/env python3
"""Frozen audit of six deferred OHLCV hypotheses; research only."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.price_prediction_engine import load_data
except ModuleNotFoundError:
    from price_prediction_engine import load_data

HORIZONS=(1,3,5,10)
COSTS=(10,20,30)
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}

def qtile(xs,q):
    xs=sorted(float(x) for x in xs if math.isfinite(float(x)))
    if not xs: raise ValueError("empty train threshold sample")
    p=(len(xs)-1)*q; lo=int(p); hi=math.ceil(p)
    return xs[lo] if lo==hi else xs[lo]*(hi-p)+xs[hi]*(p-lo)

def rolling_median(xs,end,window):
    vals=xs[max(0,end-window):end]
    return statistics.median(vals) if vals else None

def build_events(histories):
    events=[]; compression_train=[]; shock_train=[]; trend_train=[]
    for symbol,rows in histories.items():
        n=len(rows); ranges=[]; tr_pct=[]; ret20=[]
        for i,r in enumerate(rows):
            o,h,l,c=map(float,(r["open"],r["high"],r["low"],r["close"]))
            prev=float(rows[i-1]["close"]) if i else c
            ranges.append((h-l)/max(c,1e-12))
            tr_pct.append(max(h-l,abs(h-prev),abs(l-prev))/max(prev,1e-12))
            if i>=20:
                ret20.append((i,(c/float(rows[i-20]["close"]))-1))
            else: ret20.append((i,0.0))
        for i in range(25,n-1):
            r=rows[i]; o,h,l,c=map(float,(r["open"],r["high"],r["low"],r["close"]))
            prev=float(rows[i-1]["close"]); span=max(h-l,1e-12)
            loc=(c-l)/span
            med_rng=rolling_median(ranges,i,20)
            med_tr=rolling_median(tr_pct,i,20)
            if med_rng and med_rng>0:
                compression_train.append((r["date"],ranges[i]/med_rng))
            if med_tr and med_tr>0:
                shock_train.append((r["date"],tr_pct[i]/med_tr))
            trend=(c/float(rows[i-20]["close"])-1) if i>=20 else 0.0
            trend_train.append((r["date"],abs(trend)))
            # A03: second test of prior 20-session support/resistance, with rejection close.
            prior=rows[i-20:i]
            support=min(float(x["low"]) for x in prior)
            resistance=max(float(x["high"]) for x in prior)
            tol=max(med_tr or 0,0.0001)*float(prev)*0.25
            prior_support=sum(abs(float(x["low"])-support)<=tol for x in rows[max(0,i-10):i])
            prior_resist=sum(abs(float(x["high"])-resistance)<=tol for x in rows[max(0,i-10):i])
            if prior_support>=1 and abs(l-support)<=tol and loc>=0.60:
                events.append({"id":"A03_support_rejection","symbol":symbol,"i":i,"date":r["date"],"direction":1,"regime_trend":trend})
            if prior_resist>=1 and abs(h-resistance)<=tol and loc<=0.40:
                events.append({"id":"A03_resistance_rejection","symbol":symbol,"i":i,"date":r["date"],"direction":-1,"regime_trend":trend})
            # A05: three same-sign sessions and close near the current bar extreme.
            signs=[]
            for j in range(i-2,i+1):
                rr=float(rows[j]["close"])/float(rows[j-1]["close"])-1
                signs.append(1 if rr>0 else -1 if rr<0 else 0)
            if all(x==1 for x in signs) and loc>=0.80:
                for mode,direction in (("continuation",1),("exhaustion",-1)):
                    events.append({"id":"A05_"+mode,"symbol":symbol,"i":i,"date":r["date"],"direction":direction,"regime_trend":trend})
            if all(x==-1 for x in signs) and loc<=0.20:
                for mode,direction in (("continuation",-1),("exhaustion",1)):
                    events.append({"id":"A05_"+mode,"symbol":symbol,"i":i,"date":r["date"],"direction":direction,"regime_trend":trend})
            # D01: directional 5-session move followed by range contraction.
            if i>=5 and med_rng:
                move=c/float(rows[i-5]["close"])-1
                if move!=0:
                    events.append({"id":"D01_contraction_continuation","symbol":symbol,"i":i,"date":r["date"],"direction":1 if move>0 else -1,"regime_trend":trend,"compression_ratio":ranges[i]/med_rng})
            # D02: shock on previous bar, confirmation bar fails to extend its extreme and reverses close.
            if i>=1:
                shock=rows[i-1]; sh=float(shock["high"]); sl=float(shock["low"]); sc=float(shock["close"])
                shock_move=sc/float(rows[i-2]["close"])-1 if i>=2 else 0
                failed_up=shock_move>0 and h<=sh and c<sc
                failed_down=shock_move<0 and l>=sl and c>sc
                if failed_up or failed_down:
                    events.append({"id":"D02_failed_extension_reversal","symbol":symbol,"i":i,"date":r["date"],"direction":-1 if failed_up else 1,"regime_trend":trend,"shock_ratio":tr_pct[i-1]/max(rolling_median(tr_pct,i-1,20) or 1e-9,1e-9)})
    return events,compression_train,shock_train,trend_train

def stats(trades,cost):
    vals=[t["gross_bps"]-cost for t in trades]
    if not vals:return {"n":0,"mean_net_bps":None,"median_net_bps":None,"win_rate_net_pct":None,"profit_factor_net":None}
    wins=[v for v in vals if v>0]; losses=[v for v in vals if v<0]
    return {"n":len(vals),"mean_net_bps":statistics.fmean(vals),"median_net_bps":statistics.median(vals),
            "win_rate_net_pct":statistics.fmean(v>0 for v in vals)*100,
            "profit_factor_net":sum(wins)/abs(sum(losses)) if losses else (None if wins else 0.0)}

def make_trades(events,histories,horizon,thresholds):
    grouped=defaultdict(list)
    for e in events:
        if e["id"]=="D01_contraction_continuation" and e.get("compression_ratio",99)>thresholds["compression_q33"]: continue
        if e["id"]=="D02_failed_extension_reversal" and e.get("shock_ratio",0)<thresholds["shock_q90"]: continue
        grouped[(e["id"],e["symbol"])].append(e)
    trades=[]
    for (hyp,symbol),items in grouped.items():
        rows=histories[symbol]; next_free=0
        for e in sorted(items,key=lambda x:x["i"]):
            i=e["i"]; entry_i=i+1; exit_i=i+horizon
            if i<next_free or exit_i>=len(rows): continue
            entry=float(rows[entry_i]["open"]); exit_px=float(rows[exit_i]["close"])
            if entry<=0 or exit_px<=0: continue
            trades.append({"id":hyp,"symbol":symbol,"signal_date":e["date"],"entry_date":rows[entry_i]["date"],
                "exit_date":rows[exit_i]["date"],"direction":e["direction"],
                "gross_bps":((exit_px/entry-1)*e["direction"])*10000,"regime_trend":e.get("regime_trend",0.0)})
            next_free=exit_i+1
    return trades

def split(trades,start,end):
    return [t for t in trades if t["signal_date"]>=start and (end is None or t["exit_date"]<=end)]

def summarize_period(trades):
    out={"by_cost_bps":{str(c):stats(trades,c) for c in COSTS}}
    bysym=defaultdict(list)
    for t in trades:bysym[t["symbol"]].append(t)
    eligible=[stats(v,30) for v in bysym.values() if len(v)>=3]
    gross=[t["gross_bps"] for t in trades if t["gross_bps"]>0]
    out["symbol_breadth_min_3_trades"]={"eligible":len(eligible),"positive":sum(x["mean_net_bps"]>0 for x in eligible)}
    out["top_5_winners_share_positive_gross_pct"]=sum(sorted(gross,reverse=True)[:5])/sum(gross)*100 if gross else None
    return out

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    events,compression,shocks,trends=build_events(histories)
    train_compression=[v for d,v in compression if d<="2024-12-31"]
    train_shocks=[v for d,v in shocks if d<="2024-12-31"]
    train_trends=[v for d,v in trends if d<="2024-12-31"]
    thresholds={"compression_q33":qtile(train_compression,1/3),"shock_q90":qtile(train_shocks,.90),
                "trend_strength_q67":qtile(train_trends,2/3)}
    report={"run_date":date.today().isoformat(),"module":"Deferred Hypotheses A03-A05/D01-D03 Audit v1",
      "data_source":"existing persisted daily OHLCV snapshot; no candle download","universe":coverage,
      "thresholds_train_only":thresholds,
      "protocol":{"signal":"at close; enter next available instrument open; exit close after H instrument sessions",
        "horizons_sessions":list(HORIZONS),"costs_round_trip_bps":list(COSTS),
        "non_overlap":"one active trade per symbol and hypothesis/horizon; overlapping events ignored",
        "period_purging":"include only trades whose exit is inside the named period"},
      "hypotheses":{
       "A03":"Second test of prior 20-session support/resistance within 0.25 of trailing median true range; rejection close in outer 40% of bar.",
       "A04":"NOT TESTABLE from daily OHLC: intraday path/order of gap fill and rejection is unknown. Requires intraday bars.",
       "A05":"Three consecutive same-sign daily returns and close in outer 20% of bar; continuation and exhaustion directions both pre-registered.",
       "D01":"Five-session directional move followed by current range/close ratio at or below train q33 of ratio to trailing 20-session median range; continuation.",
       "D02":"Prior bar true-range ratio at/above train q90; confirmation bar fails to extend shock extreme and closes back against shock; reversal.",
       "D03":"Regime interaction audit of A03/A05 events using absolute trailing 20-session return; trend if >= train q67, otherwise sideways. Stratification only, not a separately optimized signal."},
      "results":[],"d03_regime_interactions":{},"limitations":[
       "2026 is partial and previously inspected, not a blind holdout.","Daily OHLC cannot identify intraday sequencing for A04.",
       "D03 is observational stratification; regime threshold fitted on train only.",
       "Flat costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.",
       "39-equity universe may have survivorship bias; calendar mapping incomplete; futures excluded.",
       "Trade-level expectancy is not portfolio CAGR; no allocation or concurrent capital model.","Multiple testing and post-hoc discovery risk remain. Research only; no broker or live orders."]}
    for h in HORIZONS:
        trades=make_trades(events,histories,h,thresholds)
        for hyp in sorted(set(t["id"] for t in trades)):
            ts=[t for t in trades if t["id"]==hyp]
            report["results"].append({"horizon":h,"hypothesis":hyp,"periods":{
                name:summarize_period(split(ts,start,end)) for name,(start,end) in PERIODS.items()}})
        # D03: classify A03/A05 events into trend/sideways with train-only threshold.
        for hyp in ("A03_support_rejection","A03_resistance_rejection","A05_continuation","A05_exhaustion"):
            ts=[t for t in trades if t["id"]==hyp]
            for regime,fn in (("trend",lambda t:abs(t["regime_trend"])>=thresholds["trend_strength_q67"]),
                              ("sideways",lambda t:abs(t["regime_trend"])<thresholds["trend_strength_q67"])):
                key=f"H{h}/{hyp}/{regime}"
                report["d03_regime_interactions"][key]={name:summarize_period([t for t in split(ts,start,end) if fn(t)])
                    for name,(start,end) in PERIODS.items()}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"deferred_hypotheses_audit_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"instruments":coverage["instruments"],"thresholds":thresholds,
      "summary":[{"h":x["horizon"],"hypothesis":x["hypothesis"],
       "validation_30bps":x["periods"]["validation_2025"]["by_cost_bps"]["30"],
       "test_30bps":x["periods"]["test_2026_partial"]["by_cost_bps"]["30"]} for x in report["results"]]},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports")
    a=p.parse_args();run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__":main()
