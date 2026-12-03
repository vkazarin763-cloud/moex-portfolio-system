#!/usr/bin/env python3
"""E06 high-volume price/close-location disagreement audit; research only."""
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
VARIANTS=("E06_acceptance","E06_absorption")
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}

def num(row,key):
    try:
        x=float(row[key])
        return x if math.isfinite(x) else None
    except (KeyError,TypeError,ValueError):
        return None

def detect_events(rows):
    """Past-only rolling baselines; signal labels are known at current close."""
    events={}
    for i in range(20,len(rows)):
        hist=rows[i-20:i]
        vols=[num(r,"volume") for r in hist]
        ranges=[]
        for r in hist:
            hi,lo,pc=num(r,"high"),num(r,"low"),num(r,"close")
            prev_i=rows.index(r)-1 if False else None
            if hi is not None and lo is not None and hi>=lo:
                ranges.append(hi-lo)
        valid_vol=[v for v in vols if v is not None and v>0]
        if len(valid_vol)<15 or len(ranges)<15: continue
        base_vol=statistics.median(valid_vol)
        base_range=statistics.median(ranges)
        vol,hi,lo,close,prev_close=(num(rows[i],k) for k in ("volume","high","low","close"))
        if any(x is None for x in (vol,hi,lo,close,prev_close)) or vol<=0 or hi<=lo or prev_close<=0: continue
        span=hi-lo
        clv=(2*close-hi-lo)/span
        ret=close/prev_close-1
        # Freeze the simple thresholds before looking at validation/test:
        # >=1.5x past median volume; today's range no more than 1.2x past median.
        if vol/base_vol<1.5 or span/base_range>1.2 or abs(clv)<1/3 or ret==0: continue
        loc_sign=1 if clv>0 else -1
        ret_sign=1 if ret>0 else -1
        category="acceptance" if loc_sign==ret_sign else "absorption"
        events[i]={"variant":"E06_acceptance" if category=="acceptance" else "E06_absorption",
            "direction":ret_sign if category=="acceptance" else -ret_sign,
            "volume_ratio":vol/base_vol,"range_ratio":span/base_range,
            "close_location_value":clv,"daily_return":ret}
    return events

def collect_trades(histories,horizon):
    result={k:[] for k in VARIANTS}
    for symbol,rows in histories.items():
        next_free={k:20 for k in VARIANTS}
        for i,event in detect_events(rows).items():
            key=event["variant"]; entry_i=i+1; exit_i=i+horizon
            if i<next_free[key] or exit_i>=len(rows): continue
            entry=num(rows[entry_i],"open"); exit_px=num(rows[exit_i],"close")
            if entry is None or exit_px is None or entry<=0 or exit_px<=0: continue
            direction=event["direction"]
            result[key].append({"symbol":symbol,"signal_date":rows[i]["date"],
                "entry_date":rows[entry_i]["date"],"exit_date":rows[exit_i]["date"],
                "direction":"LONG" if direction>0 else "SHORT",
                "gross_return":(exit_px/entry-1)*direction,
                "volume_ratio":event["volume_ratio"],"range_ratio":event["range_ratio"],
                "close_location_value":event["close_location_value"]})
            next_free[key]=exit_i+1
    return result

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
    return [t for t in trades if t["signal_date"]>=start and (end is None or t["exit_date"]<=end)]

def audit(trades):
    out={}
    for name,(start,end) in PERIODS.items():
        selected=split_trades(trades,start,end)
        by_symbol=defaultdict(list)
        for t in selected: by_symbol[t["symbol"]].append(t)
        eligible=[summarize(v,30) for v in by_symbol.values() if len(v)>=5]
        out[name]={"by_cost_bps":{str(c):summarize(selected,c) for c in COSTS},
            "symbol_breadth_at_30bps":{"symbols_with_at_least_5_trades":len(eligible),
                "positive_symbols":sum(x["mean_net_bps"]>0 for x in eligible)}}
    return out

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    reports=[]
    for h in HORIZONS:
        candidates=collect_trades(histories,h)
        reports.append({"horizon_sessions":h,"variants":{
            key:{"definition":("High volume + ordinary range; close-location sign agrees with close-to-close return; trade continuation."
                if key=="E06_acceptance" else
                "High volume + ordinary range; close-location sign opposes close-to-close return; trade against the close-to-close return."),
                "periods":audit(trades)} for key,trades in candidates.items()}})
    quality={"positive_volume_rows":0,"zero_or_negative_volume_rows":0,"missing_or_invalid_volume_rows":0}
    for rows in histories.values():
        for row in rows:
            v=num(row,"volume")
            if v is None: quality["missing_or_invalid_volume_rows"]+=1
            elif v<=0: quality["zero_or_negative_volume_rows"]+=1
            else: quality["positive_volume_rows"]+=1
    report={"run_date":date.today().isoformat(),"module":"Price-Volume Disagreement Batch E06 v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,"volume_quality":quality,"horizons_sessions":list(HORIZONS),
        "event_definition":{"volume":"current volume >=1.5x median of previous 20 valid positive-volume bars; at least 15 valid values",
            "range":"current high-low <=1.2x median high-low range of previous 20 bars; at least 15 valid ranges",
            "close_location":"CLV=(2*close-high-low)/(high-low); require absolute CLV >=1/3",
            "acceptance":"CLV sign agrees with close-to-close return sign; LONG on positive, SHORT on negative",
            "absorption":"CLV sign opposes close-to-close return sign; trade opposite the close-to-close return",
            "signal_timing":"after current session close; entry next available instrument open",
            "exit":"close after H=1/3/5/10 instrument sessions",
            "overlap":"one active trade per symbol, variant and horizon; overlapping signals skipped",
            "thresholds":"fixed a priori; no validation/test tuning"},
        "cost_stress_round_trip_bps_per_trade":list(COSTS),"reports":reports,
        "limitations":["This event family overlaps conceptually with earlier volume studies B03/B04; definitions differ by explicit ordinary-range filter and directional disagreement classification.",
            "No matched-control adjustment in this first audit; volume, volatility and liquidity effects may confound results.",
            "2026 is partial and not a blind independent test; multiple-testing risk remains.",
            "Next-open fill is assumed; daily bars cannot validate opening execution.",
            "Flat costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.",
            "Calendar coverage is incomplete; 39-equity universe may have survivorship bias; futures excluded.",
            "Trade statistics are not portfolio CAGR/drawdown; no allocation or concurrency capital model. Research only; no broker access or live orders."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"price_volume_disagreement_e06_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"universe":coverage,"reports":reports},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",type=Path,default=Path("reports/multi_timeframe_candles"))
    p.add_argument("--calendar",type=Path,default=Path("reports/moex_stock_calendar.json"))
    p.add_argument("--out-dir",type=Path,default=Path("reports/research"))
    a=p.parse_args(); run(a.data_dir,a.calendar,a.out_dir)
if __name__=="__main__": main()
