#!/usr/bin/env python3
"""E05 directional deceleration after a multi-session run; read-only research."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.price_prediction_engine import load_data, HORIZONS
except ModuleNotFoundError:
    from price_prediction_engine import load_data, HORIZONS

COSTS=(10,20,30)
RUN_LENGTHS=(3,4,5,6)
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}
VARIANTS=("E05_reversal","E05_continuation")

def signed_returns(rows):
    out=[]
    for i in range(1,len(rows)):
        c,p=float(rows[i]["close"]),float(rows[i-1]["close"])
        out.append(c/p-1 if c>0 and p>0 else None)
    return out

def is_decelerating_run(returns,end_index,length):
    start=end_index-length+1
    if start<0: return False
    window=returns[start:end_index+1]
    if len(window)!=length or any(x is None or x==0 for x in window): return False
    sign=1 if window[0]>0 else -1
    if any((1 if x>0 else -1)!=sign for x in window): return False
    return all(abs(window[j])>abs(window[j+1]) for j in range(length-1))

def detect_events(histories):
    events=[]
    for symbol,rows in histories.items():
        rets=signed_returns(rows)
        for i in range(1,len(rows)-1):
            for length in RUN_LENGTHS:
                if not is_decelerating_run(rets,i-1,length): continue
                sign=1 if rets[i-1]>0 else -1
                events.append({"symbol":symbol,"signal_index":i,"signal_date":rows[i]["date"],
                    "run_length":length,"run_direction":"up" if sign>0 else "down",
                    "direction_reversal":-sign,"direction_continuation":sign})
    return events

def build_trades(histories,horizon):
    by_symbol=defaultdict(list)
    for e in detect_events(histories): by_symbol[e["symbol"]].append(e)
    trades={v:[] for v in VARIANTS}
    for symbol,items in by_symbol.items():
        rows=histories[symbol]
        for variant in VARIANTS:
            next_free=0
            for e in sorted(items,key=lambda x:(x["signal_index"],x["run_length"])):
                i=e["signal_index"]
                if i<next_free or i+horizon>=len(rows): continue
                entry=float(rows[i+1]["open"]); exit_px=float(rows[i+horizon]["close"])
                if not (entry>0 and exit_px>0): continue
                direction=e["direction_reversal"] if variant=="E05_reversal" else e["direction_continuation"]
                trades[variant].append({"symbol":symbol,"signal_date":e["signal_date"],
                    "entry_date":rows[i+1]["date"],"exit_date":rows[i+horizon]["date"],
                    "run_length":e["run_length"],"run_direction":e["run_direction"],
                    "direction":"LONG" if direction>0 else "SHORT",
                    "gross_return":(exit_px/entry-1)*direction})
                next_free=i+horizon+1
    return trades

def summarize(trades,cost):
    vals=[t["gross_return"]*10000-cost for t in trades]
    if not vals: return {"n":0,"mean_net_bps":None,"median_net_bps":None,
        "win_rate_net_pct":None,"profit_factor_net":None}
    wins=[v for v in vals if v>0]; losses=[v for v in vals if v<0]
    return {"n":len(vals),"mean_net_bps":statistics.fmean(vals),
        "median_net_bps":statistics.median(vals),
        "win_rate_net_pct":statistics.fmean(v>0 for v in vals)*100,
        "profit_factor_net":sum(wins)/abs(sum(losses)) if losses else (None if wins else 0.0)}

def split_trades(trades,start,end):
    return [t for t in trades if t["signal_date"]>=start and
            (end is None or t["exit_date"]<=end)]

def segment_stats(trades):
    by_symbol=defaultdict(list); by_length=defaultdict(list)
    for t in trades:
        by_symbol[t["symbol"]].append(t); by_length[str(t["run_length"])].append(t)
    eligible=[summarize(v,30) for v in by_symbol.values() if len(v)>=5]
    return {"by_cost_bps":{str(c):summarize(trades,c) for c in COSTS},
        "symbol_breadth_at_30bps":{"symbols_with_at_least_5_trades":len(eligible),
            "positive_symbols":sum(x["mean_net_bps"]>0 for x in eligible)},
        "by_run_length_at_30bps":{k:summarize(v,30) for k,v in sorted(by_length.items())}}

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    reports=[]
    for h in HORIZONS:
        all_trades=build_trades(histories,h)
        periods={}
        for period,(start,end) in PERIODS.items():
            periods[period]={v:segment_stats(split_trades(all_trades[v],start,end)) for v in VARIANTS}
        reports.append({"holding_horizon_sessions":h,"periods":periods,
            "total_events_detected":len(detect_events(histories))})
    report={"run_date":date.today().isoformat(),"module":"Directional Deceleration Batch E05 v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,
        "event_definition":{"run_lengths_sessions":list(RUN_LENGTHS),
            "direction":"3, 4, 5 or 6 consecutive non-zero close-to-close returns with identical sign and strictly monotonically shrinking absolute daily returns",
            "signal_timing":"after signal-day close, once the full run is observable",
            "variants":{"E05_reversal":"trade opposite the run direction",
                "E05_continuation":"trade in the run direction"},
            "entry_exit":"enter next available instrument open; exit close after H instrument sessions",
            "overlap":"one open trade per symbol, variant and horizon; signals while a position is open are skipped",
            "selection":"all run lengths pooled; no threshold tuning or variant selection on validation/test"},
        "cost_stress_round_trip_bps_per_trade":list(COSTS),"reports":reports,
        "limitations":["2026 is partial and not a blind independent test; exploratory multiple-testing risk remains.",
            "Daily bars cannot establish intraday execution quality; next-open fill is assumed.",
            "Calendar mapping is incomplete; instrument-local sessions are used.",
            "Flat costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.",
            "No matched-control adjustment in this first audit; run-length composition may confound results.",
            "Trade-level conditional results are not portfolio CAGR or drawdown; no allocation/concurrency capital model.",
            "39-equity universe may have survivorship bias; futures excluded. Research only; no broker access or live orders."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"directional_deceleration_e05_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"instruments":coverage["instruments"],"summary":[
        {"h":r["holding_horizon_sessions"],"periods":r["periods"]} for r in reports]},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",type=Path,default=Path("reports/multi_timeframe_candles"))
    p.add_argument("--calendar",type=Path,default=Path("reports/moex_stock_calendar.json"))
    p.add_argument("--out-dir",type=Path,default=Path("reports/research"))
    a=p.parse_args(); run(a.data_dir,a.calendar,a.out_dir)
if __name__=="__main__": main()
