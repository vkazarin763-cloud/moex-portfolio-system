#!/usr/bin/env python3
"""E08 multi-session close-location persistence audit; research only."""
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
STREAK=3
CLV_MIN=0.50
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}

def val(row,key):
    try:
        x=float(row[key])
        return x if math.isfinite(x) else None
    except (KeyError,TypeError,ValueError):
        return None

def quantile(values,q):
    xs=sorted(values)
    if not xs: raise ValueError("empty quantile sample")
    pos=(len(xs)-1)*q
    lo=int(pos); hi=min(lo+1,len(xs)-1)
    return xs[lo]+(xs[hi]-xs[lo])*(pos-lo)

def detect_events(histories):
    events=[]
    for symbol,rows in histories.items():
        for i in range(STREAK,len(rows)):
            clvs=[]
            valid=True
            for j in range(i-STREAK+1,i+1):
                hi,lo,cl=val(rows[j],"high"),val(rows[j],"low"),val(rows[j],"close")
                if hi is None or lo is None or cl is None or hi<=lo:
                    valid=False; break
                clv=(2*cl-hi-lo)/(hi-lo)
                clvs.append(clv)
            if not valid: continue
            sign=1 if all(x>=CLV_MIN for x in clvs) else (-1 if all(x<=-CLV_MIN for x in clvs) else 0)
            if not sign: continue
            now,past=val(rows[i],"close"),val(rows[i-STREAK],"close")
            if now is None or past is None or now<=0 or past<=0: continue
            events.append({"symbol":symbol,"index":i,"signal_date":rows[i]["date"],
                "clv_sign":sign,"clv_min_abs":min(abs(x) for x in clvs),
                "cumulative_return":now/past-1})
    return events

def fit_buckets(events):
    train=[e["cumulative_return"] for e in events if e["signal_date"]<="2024-12-31"]
    if len(train)<100: raise SystemExit(f"Too few E08 training events: {len(train)}")
    q33,q67=quantile(train,1/3),quantile(train,2/3)
    return {"train_events":len(train),"cumulative_return_q33":q33,
            "cumulative_return_q67":q67,
            "bucket_rule":"falling <= train q33; flat between q33 and q67; rising >= train q67"}

def bucket_for(value,thresholds):
    if value<=thresholds["cumulative_return_q33"]: return "falling"
    if value>=thresholds["cumulative_return_q67"]: return "rising"
    return "flat"

def backtest(histories,events,thresholds,horizon):
    out=defaultdict(list)
    by_symbol=defaultdict(list)
    for e in events: by_symbol[e["symbol"]].append(e)
    for symbol,es in by_symbol.items():
        rows=histories[symbol]; next_free=0
        for e in sorted(es,key=lambda x:x["index"]):
            i=e["index"]
            if i<next_free or i+1+horizon>=len(rows): continue
            entry=val(rows[i+1],"open"); exit_px=val(rows[i+horizon],"close")
            if entry is None or exit_px is None or entry<=0 or exit_px<=0: continue
            b=bucket_for(e["cumulative_return"],thresholds)
            for variant,direction in (("continuation",e["clv_sign"]),("reversal",-e["clv_sign"])):
                key=(b,variant)
                out[key].append({"symbol":symbol,"signal_date":e["signal_date"],
                    "entry_date":rows[i+1]["date"],"exit_date":rows[i+horizon]["date"],
                    "gross_return":(exit_px/entry-1)*direction})
            next_free=i+horizon
    return out

def stats(trades,cost):
    xs=[t["gross_return"]*10000-cost for t in trades]
    wins=[x for x in xs if x>0]; losses=[x for x in xs if x<0]
    by=defaultdict(list)
    for t,x in zip(trades,xs): by[t["symbol"]].append(x)
    eligible=[v for v in by.values() if len(v)>=3]
    return {"n":len(xs),"mean_net_bps":statistics.fmean(xs) if xs else None,
        "median_net_bps":statistics.median(xs) if xs else None,
        "win_rate_net_pct":100*len(wins)/len(xs) if xs else None,
        "profit_factor_net":sum(wins)/abs(sum(losses)) if losses else (None if wins else 0),
        "symbols_with_at_least_3_trades":len(eligible),
        "positive_symbols_at_least_3_trades":sum(statistics.fmean(v)>0 for v in eligible)}

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    events=detect_events(histories)
    thresholds=fit_buckets(events)
    report_h=[]
    for h in HORIZONS:
        trades=backtest(histories,events,thresholds,h)
        periods={}
        for pname,(start,end) in PERIODS.items():
            cells={}
            for bucket in ("falling","flat","rising"):
                for variant in ("continuation","reversal"):
                    selected=[t for t in trades[(bucket,variant)]
                        if t["signal_date"]>=start and
                        (end is None or t["exit_date"]<=end)]
                    cells[f"{bucket}_{variant}"]={"by_cost_bps":{
                        str(c):stats(selected,c) for c in COSTS}}
            periods[pname]=cells
        report_h.append({"horizon_sessions":h,"periods":periods})
    report={"run_date":date.today().isoformat(),
        "module":"E08 Multi-session Close-Location Persistence v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,"thresholds":thresholds,
        "event_definition":{"clv":"(2*close-high-low)/(high-low); zero-range and invalid bars excluded",
            "persistence":"three consecutive instrument sessions with CLV >= +0.50 or <= -0.50",
            "price_path_buckets":"three-session cumulative close return classified using train-only q33/q67",
            "variants":"continuation follows CLV sign; reversal takes opposite direction",
            "timing":"signal after third close; entry next available open; exit close after H instrument sessions",
            "overlap":"one active event per symbol/horizon; skip events while prior trade is open",
            "costs":"assumed round-trip 10/20/30 bps; not measured execution costs"},
        "data_quality":{"last_candle_date":max((r["date"] for rows in histories.values() for r in rows),default=None),
            "symbols_loaded":len(histories),"event_count":len(events),
            "invalid_zero_range_bars_excluded":True,"calendar_unmapped_dates":coverage.get("unmapped_calendar_dates")},
        "results":report_h,
        "limitations":["daily OHLC cannot model intraday path or exact next-open fills",
            "2026 is partial and not an untouched future holdout",
            "universe survivorship and corporate-action limitations remain",
            "trade expectancy is not portfolio CAGR; no allocation or concurrency model",
            "bucket thresholds are fitted on train only; no matched-control adjustment in v1",
            "flat cost assumptions do not establish executable liquidity"],
        "decision":"exploratory audit only; no strategy approval or 15% annualized portfolio claim"}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"close_location_persistence_e08_report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    print(json.dumps({"events":len(events),"thresholds":thresholds,
        "report":"reports/research/close_location_persistence_e08_report.json"},ensure_ascii=False))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",type=Path,default=Path("reports/multi_timeframe_candles"))
    p.add_argument("--calendar",type=Path,default=Path("reports/moex_stock_calendar.json"))
    p.add_argument("--out-dir",type=Path,default=Path("reports/research"))
    a=p.parse_args(); run(a.data_dir,a.calendar,a.out_dir)
if __name__=="__main__": main()
