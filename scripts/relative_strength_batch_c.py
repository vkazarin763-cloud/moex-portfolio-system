#!/usr/bin/env python3
"""Cross-sectional relative-strength hypotheses; stored daily data only."""
from __future__ import annotations
import argparse, csv, json, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.price_prediction_engine import load_data, HORIZONS
except ModuleNotFoundError:
    from price_prediction_engine import load_data, HORIZONS

COSTS=(10,20,30)
LOOKBACKS=(20,60,120)
SKIP=5
TOP_FRACTION=0.20
MIN_CROSS_SECTION=10
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}

def close(row):
    try:
        v=float(row["close"])
        return v if v>0 else None
    except (KeyError,TypeError,ValueError):
        return None

def open_price(row):
    try:
        v=float(row["open"])
        return v if v>0 else None
    except (KeyError,TypeError,ValueError):
        return None

def build_index(histories):
    by_symbol={}
    date_maps={}
    for symbol,rows in histories.items():
        by_symbol[symbol]=rows
        date_maps[symbol]={r["date"]:i for i,r in enumerate(rows)}
    return by_symbol,date_maps

def rank_on_date(histories,date_maps,signal_date,lookback):
    scores={}
    for symbol,rows in histories.items():
        i=date_maps[symbol].get(signal_date)
        if i is None or i-lookback-SKIP<0: continue
        now=close(rows[i-SKIP])
        past=close(rows[i-lookback-SKIP])
        if now is None or past is None: continue
        scores[symbol]=now/past-1
    if len(scores)<MIN_CROSS_SECTION: return None
    ordered=sorted(scores.items(),key=lambda x:(x[1],x[0]))
    n=max(1,int(len(ordered)*TOP_FRACTION))
    bottom={s for s,_ in ordered[:n]}
    top={s for s,_ in ordered[-n:]}
    median=statistics.median(scores.values())
    return {"scores":scores,"top":top,"bottom":bottom,"median":median,
            "cross_section_n":len(scores)}

def make_cohorts(histories,lookback,horizon):
    _,date_maps=build_index(histories)
    common=sorted(set.intersection(*(set(m) for m in date_maps.values())))
    cohorts=[]
    # Rebalance every H common sessions, so cohorts do not overlap in calendar time.
    for offset in range(lookback+SKIP, len(common)-horizon, horizon):
        signal_date=common[offset]
        ranking=rank_on_date(histories,date_maps,signal_date,lookback)
        if ranking is None: continue
        legs={"long":[],"short":[]}
        for leg,selected,direction in (("long",ranking["top"],1),("short",ranking["bottom"],-1)):
            for symbol in selected:
                rows=histories[symbol]; i=date_maps[symbol][signal_date]
                if i+1+horizon>=len(rows): continue
                entry=open_price(rows[i+1]); exit_px=close(rows[i+horizon])
                if entry is None or exit_px is None: continue
                legs[leg].append({"symbol":symbol,"signal_date":signal_date,
                    "entry_date":rows[i+1]["date"],"exit_date":rows[i+horizon]["date"],
                    "gross_return":(exit_px/entry-1)*direction})
        if legs["long"] and legs["short"]:
            cohorts.append({"signal_date":signal_date,"cross_section_n":ranking["cross_section_n"],
                "long":legs["long"],"short":legs["short"]})
    return cohorts

def period_cohorts(cohorts,start,end):
    return [c for c in cohorts if c["signal_date"]>=start and
            (end is None or max(t["exit_date"] for t in c["long"]+c["short"])<=end)]

def leg_stats(trades,cost):
    vals=[t["gross_return"]*10000-cost for t in trades]
    if not vals: return {"n":0,"mean_net_bps":None,"median_net_bps":None,
        "win_rate_net_pct":None,"profit_factor_net":None}
    wins=[v for v in vals if v>0]; losses=[v for v in vals if v<0]
    return {"n":len(vals),"mean_net_bps":statistics.fmean(vals),
        "median_net_bps":statistics.median(vals),
        "win_rate_net_pct":statistics.fmean(v>0 for v in vals)*100,
        "profit_factor_net":sum(wins)/abs(sum(losses)) if losses else (None if wins else 0.0)}

def cohort_stats(cohorts,cost):
    long=[t for c in cohorts for t in c["long"]]
    short=[t for c in cohorts for t in c["short"]]
    paired=[]
    for c in cohorts:
        lr=statistics.fmean(t["gross_return"] for t in c["long"])
        sr=statistics.fmean(t["gross_return"] for t in c["short"])
        paired.append((lr-sr)*0.5*10000-2*cost)
    return {"cohorts":len(cohorts),"long_leg":leg_stats(long,cost),
        "short_leg":leg_stats(short,cost),
        "long_short_spread":{"n_cohorts":len(paired),
            "mean_net_bps_per_half_gross_exposure":statistics.fmean(paired) if paired else None,
            "median_net_bps_per_half_gross_exposure":statistics.median(paired) if paired else None,
            "positive_cohort_pct":statistics.fmean(x>0 for x in paired)*100 if paired else None}}

def symbol_breadth(cohorts,cost,leg):
    trades=[t for c in cohorts for t in c[leg]]
    by=defaultdict(list)
    for t in trades: by[t["symbol"]].append(t)
    stats={s:leg_stats(ts,cost) for s,ts in by.items()}
    enough=[v for v in stats.values() if v["n"]>=5]
    return {"symbols_with_at_least_5_trades":len(enough),
        "positive_symbols":sum(v["mean_net_bps"]>0 for v in enough),
        "by_symbol":stats}

def audit(cohorts):
    result={}
    for period,(start,end) in PERIODS.items():
        cs=period_cohorts(cohorts,start,end)
        result[period]={"by_cost_bps":{str(c):cohort_stats(cs,c) for c in COSTS},
            "long_symbol_breadth_at_30bps":symbol_breadth(cs,30,"long"),
            "short_symbol_breadth_at_30bps":symbol_breadth(cs,30,"short")}
    return result

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    reports=[]
    for lookback in LOOKBACKS:
        for h in HORIZONS:
            cohorts=make_cohorts(histories,lookback,h)
            reports.append({"lookback_sessions":lookback,"skip_recent_sessions":SKIP,
                "holding_horizon_sessions":h,"top_bottom_fraction":TOP_FRACTION,
                "definition":"At each common date, rank all eligible equities by trailing close-to-close return over lookback ending 5 sessions earlier. Long top quintile, short bottom quintile. Equal weight each side; rebalance every H common sessions; entry next instrument open, exit close after H instrument sessions.",
                "periods":audit(cohorts)})
    report={"run_date":date.today().isoformat(),
        "module":"Cross-sectional Relative Strength Batch C v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,"lookbacks_sessions":list(LOOKBACKS),
        "skip_recent_sessions":SKIP,"horizons_sessions":list(HORIZONS),
        "ranking":"Cross-sectional trailing returns; common signal dates; top/bottom 20%; equal-weighted legs.",
        "cost_stress_round_trip_bps_per_leg":list(COSTS),
        "paired_cost":"Long-short spread deducts one round-trip cost from each leg (2 x per-leg cost).",
        "reports":reports,
        "limitations":["Exploratory multiple-testing risk across lookbacks and horizons.",
            "2026 is partial and is not a blind independent test; candidate family was explored after prior batches.",
            "Common-date intersection reduces but does not eliminate session-calendar/data issues.",
            "The 39-stock universe may have survivorship bias; this batch excludes futures.",
            "Flat costs are assumptions, not measured ticker-specific execution costs; short borrow, financing, corporate actions, taxes, spread and market impact are not fully modelled.",
            "Equal-weighted cohort returns are research diagnostics, not a fully executable account equity curve; no CAGR/drawdown claim.",
            "Research only; no broker connection or live orders."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"relative_strength_batch_c_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"instruments":coverage["instruments"],"summary":[
        {"lookback":r["lookback_sessions"],"h":r["holding_horizon_sessions"],
         "validation_30bps":r["periods"]["validation_2025"]["by_cost_bps"]["30"],
         "test_30bps":r["periods"]["test_2026_partial"]["by_cost_bps"]["30"]}
        for r in reports]},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports")
    a=p.parse_args();run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__":main()
