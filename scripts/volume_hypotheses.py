#!/usr/bin/env python3
"""Indicator-free volume/participation hypothesis batch B; research only."""
from __future__ import annotations
import argparse, json, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path

try:
    from scripts.price_prediction_engine import load_data, HORIZONS
except ModuleNotFoundError:
    from price_prediction_engine import load_data, HORIZONS

COSTS=(10,20,30)
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}
KEYS=("B01_volume_climax_reversal","B02_weak_volume_breakout_failure",
      "B03_volume_surge_absorption","B04_volume_surge_initiative")

def _num(row,key):
    try:
        value=float(row[key])
        return value if value==value and abs(value)!=float("inf") else None
    except (KeyError,TypeError,ValueError):
        return None

def volume_events(rows):
    """Causal event labels; all rolling reference values exclude the event bar."""
    events={}
    for i in range(20,len(rows)):
        window=rows[i-20:i]
        vols=[_num(r,"volume") for r in window]
        ranges=[]
        for r in window:
            hi,lo=_num(r,"high"),_num(r,"low")
            if hi is not None and lo is not None and hi>=lo:
                ranges.append(hi-lo)
        current=rows[i]
        vol=_num(current,"volume")
        hi,lo,close=(_num(current,k) for k in ("high","low","close"))
        if (vol is None or vol<=0 or len([v for v in vols if v is not None and v>0])<15
                or len(ranges)<15 or hi is None or lo is None or close is None or hi<lo):
            continue
        base_vol=statistics.median(v for v in vols if v is not None and v>0)
        base_range=statistics.median(ranges)
        span=max(hi-lo,1e-12)
        location=(close-lo)/span
        vol_ratio=vol/base_vol if base_vol>0 else 0
        range_ratio=(hi-lo)/max(base_range,1e-12)
        prior_close=_num(rows[i-1],"close")
        older_close=_num(rows[i-4],"close")
        if prior_close is None or older_close is None or older_close<=0:
            continue
        prior_move=prior_close/older_close-1
        # B01: a strong preceding move, climax volume + wide bar, then close against that move.
        climax=vol_ratio>=2.0 and range_ratio>=1.5 and abs(prior_move)>=0.015
        b01=(climax and ((prior_move>0 and location<=1/3) or
                         (prior_move<0 and location>=2/3)))
        # B02: close breaks the previous 10-bar extreme, but volume is unusually weak.
        prior10=rows[i-10:i]
        prior_high=max(_num(r,"high") for r in prior10 if _num(r,"high") is not None)
        prior_low=min(_num(r,"low") for r in prior10 if _num(r,"low") is not None)
        weak_break=(vol_ratio<=0.8 and ((close>prior_high) or (close<prior_low)))
        # B03/B04 separate high-volume narrow-range absorption from high-volume initiative.
        surge=vol_ratio>=2.0
        events[i]={
            "B01_volume_climax_reversal": bool(b01),
            "B01_direction": -1 if prior_move>0 else 1,
            "B02_weak_volume_breakout_failure": bool(weak_break),
            "B02_direction": -1 if close>prior_high else 1,
            "B03_volume_surge_absorption": bool(surge and range_ratio<=0.8 and
                                                 (location>=2/3 or location<=1/3)),
            "B03_direction": 1 if location>=2/3 else -1,
            "B04_volume_surge_initiative": bool(surge and range_ratio>=1.5 and
                                                 (location>=2/3 or location<=1/3)),
            "B04_direction": 1 if location>=2/3 else -1,
            "volume_ratio":vol_ratio,"range_ratio":range_ratio,
            "close_location":location,
        }
    return events

def collect_trades(histories,horizon):
    result={k:[] for k in KEYS}
    for symbol,rows in histories.items():
        events=volume_events(rows)
        next_free={k:20 for k in KEYS}
        for i,event in events.items():
            entry_i,exit_i=i+1,i+horizon
            if exit_i>=len(rows): continue
            for key in KEYS:
                if not event[key] or i<next_free[key]: continue
                entry=_num(rows[entry_i],"open"); exit_price=_num(rows[exit_i],"close")
                if entry is None or exit_price is None or entry<=0 or exit_price<=0: continue
                direction=event[key.replace("reversal","direction")] if False else event[key.split("_")[0]+"_direction"]
                result[key].append({"symbol":symbol,"signal_date":rows[i]["date"],
                    "entry_date":rows[entry_i]["date"],"exit_date":rows[exit_i]["date"],
                    "direction":"LONG" if direction==1 else "SHORT",
                    "gross_return":(exit_price/entry-1)*direction,
                    "volume_ratio":event["volume_ratio"],"range_ratio":event["range_ratio"]})
                next_free[key]=exit_i+1
    return result

def summarize(trades,cost):
    if not trades: return {"n":0,"mean_net_bps":None,"median_net_bps":None,
                           "win_rate_net_pct":None,"profit_factor_net":None}
    vals=[t["gross_return"]*10000-cost for t in trades]
    wins=[v for v in vals if v>0]; losses=[v for v in vals if v<0]
    return {"n":len(vals),"mean_net_bps":statistics.fmean(vals),
            "median_net_bps":statistics.median(vals),
            "win_rate_net_pct":statistics.fmean(v>0 for v in vals)*100,
            "profit_factor_net":sum(wins)/abs(sum(losses)) if losses else (None if wins else 0.0)}

def split_trades(trades,start,end):
    return [t for t in trades if t["signal_date"]>=start and (end is None or t["exit_date"]<=end)]

def grouped(trades,cost,key):
    groups=defaultdict(list)
    for t in trades: groups[key(t)].append(t)
    return {str(k):summarize(v,cost) for k,v in sorted(groups.items())}

def audit(trades):
    periods={}
    for name,(start,end) in PERIODS.items():
        selected=split_trades(trades,start,end)
        by_symbol=grouped(selected,30,lambda t:t["symbol"])
        symbol_min=[v for v in by_symbol.values() if v["n"]>=10]
        gross=[t["gross_return"]*10000 for t in selected]
        positive=sum(v for v in gross if v>0)
        periods[name]={
            "by_cost_bps":{str(c):summarize(selected,c) for c in COSTS},
            "by_symbol_at_30bps":by_symbol,
            "symbol_breadth_at_30bps":{"symbols_with_at_least_10_trades":len(symbol_min),
                "positive_symbols_with_at_least_10_trades":sum(v["mean_net_bps"]>0 for v in symbol_min)},
            "top_5_winners_share_of_positive_gross_pnl_pct":
                sum(sorted((v for v in gross if v>0),reverse=True)[:5])/positive*100 if positive>0 else None}
    return periods

DEFINITIONS={
"B01_volume_climax_reversal":"At least 2x prior-20-session median volume, range at least 1.5x prior-20 median range, prior 3-session move at least 1.5%; close in opposite third of range. Fade prior move.",
"B02_weak_volume_breakout_failure":"Close breaks above/below prior 10-session high/low while volume is at most 0.8x prior-20 median. Fade the breakout.",
"B03_volume_surge_absorption":"At least 2x prior-20 median volume while range is at most 0.8x prior-20 median range; direction from close location in upper/lower third.",
"B04_volume_surge_initiative":"At least 2x prior-20 median volume and range at least 1.5x prior-20 median range; direction from close location in upper/lower third."}

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    volume_rows=zero_rows=missing_rows=0
    for rows in histories.values():
        for row in rows:
            v=_num(row,"volume")
            if v is None: missing_rows+=1
            elif v<=0: zero_rows+=1
            else: volume_rows+=1
    reports=[]
    for h in HORIZONS:
        candidates=collect_trades(histories,h)
        for key,trades in candidates.items():
            reports.append({"horizon_sessions":h,"hypothesis_id":key,
                "definition":DEFINITIONS[key],"non_overlapping":True,
                "signal_known_at_close":True,"periods":audit(trades)})
    report={"run_date":date.today().isoformat(),
        "module":"Indicator-free Volume and Participation Hypotheses Batch B v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily candle snapshot; no candle download",
        "universe":coverage,"volume_quality":{"positive_volume_rows":volume_rows,
            "zero_or_negative_volume_rows":zero_rows,"missing_or_invalid_volume_rows":missing_rows},
        "horizons_sessions":list(HORIZONS),
        "execution":"Signal at close; entry next session open; exit at close after H sessions; one active trade per symbol and hypothesis; overlapping events ignored.",
        "cost_stress_round_trip_bps":list(COSTS),
        "hypotheses":[{"id":k,"name":k.replace("_"," "),"definition":DEFINITIONS[k]} for k in KEYS],
        "results":reports,
        "limitations":["Exploratory candidate batch; multiple hypotheses/horizons create multiple-testing risk.",
            "2026 is partial through saved snapshot end and is not a blind independent test.",
            "Volume is the volume field in the stored daily data; instrument-specific units/quality may differ.",
            "Flat costs are assumptions, not measured ticker-specific execution costs.",
            "Dividends, corporate actions, taxes, financing, borrow, spread and market impact are not fully modelled.",
            "Calendar mapping is incomplete; survivorship bias may remain. Equities only; no futures.",
            "Trade statistics are not portfolio CAGR or drawdown; no allocation model. Research only; no live orders."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"volume_hypotheses_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"instruments":coverage["instruments"],"volume_quality":report["volume_quality"],
        "summary":[{"h":r["horizon_sessions"],"hypothesis":r["hypothesis_id"],
          "validation_30bps":r["periods"]["validation_2025"]["by_cost_bps"]["30"],
          "test_30bps":r["periods"]["test_2026_partial"]["by_cost_bps"]["30"]} for r in reports]},
        ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports")
    a=p.parse_args();run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__":main()
