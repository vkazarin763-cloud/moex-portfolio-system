#!/usr/bin/env python3
"""First batch of indicator-free price-structure hypotheses; research only."""\n# Batch A definitions are frozen before reading validation/test outcomes.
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

def structure_events(rows):
    """Return causal event labels for bars; each label is known at that bar's close."""
    events={}
    for i in range(20,len(rows)):
        prev=rows[i-1]
        high_seq=[float(rows[j]["high"]) for j in (i-3,i-2,i-1)]
        low_seq=[float(rows[j]["low"]) for j in (i-3,i-2,i-1)]
        close=float(rows[i]["close"]); prev_close=float(prev["close"])
        # A01: three lower highs + an intraday reclaim attempt that fails by the close.
        lower_high_failure=(high_seq[0]>high_seq[1]>high_seq[2]
                            and float(rows[i]["high"])>prev_close and close<prev_close)
        # Mirrored A01: three higher lows + failed breakdown attempt.
        higher_low_failure=(low_seq[0]<low_seq[1]<low_seq[2]
                            and float(rows[i]["low"])<prev_close and close>prev_close)
        # A02: strict inside bar; direction is fixed by close location within its range.
        inside=(float(rows[i]["high"])<=float(prev["high"])
                and float(rows[i]["low"])>=float(prev["low"]))
        span=max(float(rows[i]["high"])-float(rows[i]["low"]),1e-12)
        close_location=(close-float(rows[i]["low"]))/span
        events[i]={
            "A01_SHORT_failed_reclaim": lower_high_failure,
            "A01_LONG_failed_breakdown": higher_low_failure,
            "A02_inside_day": inside,
            "A02_direction": 1 if close_location>=0.5 else -1,
            "A02_close_location": close_location,
        }
    return events

def collect_trades(histories,horizon):
    result={"A01_SHORT_failed_reclaim":[],"A01_LONG_failed_breakdown":[],"A02_inside_day":[]}
    for symbol,rows in histories.items():
        events=structure_events(rows)
        next_free={key:20 for key in result}
        for i,event in events.items():
            entry_i,exit_i=i+1,i+horizon
            if exit_i>=len(rows): continue
            for key in result:
                if not event[key] or i<next_free[key]: continue
                entry=float(rows[entry_i]["open"]); exit_price=float(rows[exit_i]["close"])
                if entry<=0 or exit_price<=0: continue
                direction=event["A02_direction"] if key=="A02_inside_day" else (1 if key=="A01_LONG_failed_breakdown" else -1)
                result[key].append({"symbol":symbol,"signal_date":rows[i]["date"],
                    "entry_date":rows[entry_i]["date"],"exit_date":rows[exit_i]["date"],
                    "direction":"LONG" if direction==1 else "SHORT",
                    "gross_return":(exit_price/entry-1)*direction,
                    "close_location":event["A02_close_location"]})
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

def audit(hypothesis,trades):
    periods={}
    for name,(start,end) in PERIODS.items():
        selected=split_trades(trades,start,end)
        by_symbol=grouped(selected,30,lambda t:t["symbol"])
        by_year=grouped(selected,30,lambda t:t["entry_date"][:4])
        symbol_min=[v for v in by_symbol.values() if v["n"]>=10]
        periods[name]={
            "by_cost_bps":{str(c):summarize(selected,c) for c in COSTS},
            "by_symbol_at_30bps":by_symbol,
            "by_year_at_30bps":by_year,
            "symbol_breadth_at_30bps":{"symbols_with_at_least_10_trades":len(symbol_min),
                "positive_symbols_with_at_least_10_trades":sum(v["mean_net_bps"]>0 for v in symbol_min)},
            "top_5_trade_pnl_share_notional":None,
        }
        # A simple outlier-dependence diagnostic: fraction of positive gross P&L from top five winners.
        gross=[t["gross_return"]*10000 for t in selected]
        positive=sum(v for v in gross if v>0)
        periods[name]["top_5_winners_share_of_positive_gross_pnl_pct"]=(
            sum(sorted((v for v in gross if v>0),reverse=True)[:5])/positive*100 if positive>0 else None)
    return periods

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    reports=[]
    for h in HORIZONS:
        candidates=collect_trades(histories,h)
        for key,trades in candidates.items():
            reports.append({"horizon_sessions":h,"hypothesis_id":key,
                "definition":{
                    "A01_SHORT_failed_reclaim":"Three consecutive lower highs; event bar trades above prior close but closes below it. SHORT at next open.",
                    "A01_LONG_failed_breakdown":"Three consecutive higher lows; event bar trades below prior close but closes above it. LONG at next open.",
                    "A02_inside_day":"Current high/low contained within prior bar; LONG if close is in upper half of own range, otherwise SHORT. Entry next open."
                }[key],
                "non_overlapping":True,"signal_known_at_close":True,
                "periods":audit(key,trades)})
    report={"run_date":date.today().isoformat(),"module":"Indicator-free Price Structure Hypotheses Batch A v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily candle snapshot; no candle download",
        "universe":coverage,"horizons_sessions":list(HORIZONS),
        "execution":"Signal at close; entry next session open; exit at close after H sessions; one active trade per symbol and hypothesis; overlapping events ignored.",
        "cost_stress_round_trip_bps":list(COSTS),
        "hypotheses":[
            {"id":"A01","name":"Failed reclaim after lower highs / failed breakdown after higher lows",
             "rationale":"A sequence of progressively weaker highs followed by a failed reclaim may indicate supply; the mirrored structure may indicate demand."},
            {"id":"A02","name":"Inside-day compression with close-location direction",
             "rationale":"A narrow bar contained by the prior range may precede expansion; close location is used as a pre-registered directional cue."}],
        "results":reports,
        "limitations":["Exploratory candidate batch; many hypotheses and horizons create multiple-testing risk.",
            "2026 is partial through the saved snapshot end; no fully blind independent confirmation.",
            "Daily OHLC cannot reveal intraday event ordering beyond OHLC bounds; definitions avoid assuming a specific path.",
            "Flat costs are assumptions, not measured ticker-specific execution costs.",
            "Dividends, corporate actions, taxes, financing, borrow, spread and market impact are not fully modelled.",
            "Calendar mapping is incomplete; survivorship bias may remain. Equities only; no futures.",
            "Trade statistics are not portfolio CAGR or drawdown; no allocation model. Research only; no live orders."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"price_structure_hypotheses_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"instruments":coverage["instruments"],"summary":[
        {"h":r["horizon_sessions"],"hypothesis":r["hypothesis_id"],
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
