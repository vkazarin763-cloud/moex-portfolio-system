#!/usr/bin/env python3
"""Market breadth thrust and breadth/price divergence hypotheses; stored data only."""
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
MIN_CROSS_SECTION=10
LOOKBACK=20
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}
STRATEGIES=("E04A_breadth_thrust","E04B_breadth_price_divergence")

def build_market_series(histories):
    by_date=defaultdict(list)
    for symbol,rows in histories.items():
        for i in range(1,len(rows)):
            try:
                c=float(rows[i]["close"]); p=float(rows[i-1]["close"])
                if c>0 and p>0 and math.isfinite(c) and math.isfinite(p):
                    by_date[rows[i]["date"]].append((symbol,c/p-1))
            except (KeyError,TypeError,ValueError):
                continue
    dates=sorted(d for d,x in by_date.items() if len(x)>=MIN_CROSS_SECTION)
    proxy={}; breadth={}; counts={}
    for d in dates:
        rs=[r for _,r in by_date[d]]
        proxy[d]=statistics.median(rs)
        breadth[d]=sum(r>0 for r in rs)/len(rs)
        counts[d]=len(rs)
    return dates,proxy,breadth,counts

def detect_signals(dates,proxy,breadth):
    """Fixed, pre-registered thresholds; all signals are known at that date's close."""
    signals={k:[] for k in STRATEGIES}
    # Convert daily median returns into a cumulative market-proxy level before
    # detecting 20-session price highs/lows; do not compare daily returns as prices.
    levels={}
    level=1.0
    for d in dates:
        level *= 1.0 + proxy[d]
        levels[d]=level
    for i,d in enumerate(dates):
        # A: breadth moves from <=30% to >=70%, or vice versa, within 1-3 sessions.
        for lag in (1,2,3):
            if i<lag: continue
            old=breadth[dates[i-lag]]; new=breadth[d]
            if old<=0.30 and new>=0.70:
                signals[STRATEGIES[0]].append({"date":d,"direction":1,"event":"bullish_thrust","lag":lag})
                break
            if old>=0.70 and new<=0.30:
                signals[STRATEGIES[0]].append({"date":d,"direction":-1,"event":"bearish_thrust","lag":lag})
                break
        # B: 20-session cumulative proxy extreme with weak/non-confirming breadth.
        # Thresholds deliberately leave a 20pp buffer around 50% to avoid
        # making the proxy sign and breadth mechanically identical.
        if i<LOOKBACK-1: continue
        window=dates[i-LOOKBACK+1:i+1]
        vals=[levels[x] for x in window]
        if levels[d]>=max(vals) and breadth[d]<0.70:
            signals[STRATEGIES[1]].append({"date":d,"direction":-1,"event":"price_high_breadth_weak"})
        elif levels[d]<=min(vals) and breadth[d]>0.30:
            signals[STRATEGIES[1]].append({"date":d,"direction":1,"event":"price_low_breadth_resilient"})
    # Deduplicate multiple lag matches on the same date.
    for key in signals:
        unique={}
        for s in signals[key]: unique[(s["date"],s["direction"])]=s
        signals[key]=sorted(unique.values(),key=lambda x:x["date"])
    return signals

def build_trades(histories,signals,horizon):
    trades={k:[] for k in STRATEGIES}
    maps={s:{r["date"]:i for i,r in enumerate(rows)} for s,rows in histories.items()}
    for strategy,events in signals.items():
        next_free={s:0 for s in histories}
        for event in events:
            d=event["date"]; direction=event["direction"]
            for symbol,rows in histories.items():
                i=maps[symbol].get(d)
                if i is None or i<next_free[symbol] or i+1+horizon>=len(rows): continue
                try:
                    entry=float(rows[i+1]["open"]); exit_px=float(rows[i+horizon]["close"])
                except (KeyError,TypeError,ValueError): continue
                if not (entry>0 and exit_px>0 and math.isfinite(entry) and math.isfinite(exit_px)): continue
                trades[strategy].append({"symbol":symbol,"signal_date":d,
                    "entry_date":rows[i+1]["date"],"exit_date":rows[i+horizon]["date"],
                    "direction":"LONG" if direction>0 else "SHORT",
                    "gross_return":(exit_px/entry-1)*direction,"event":event["event"]})
                next_free[symbol]=i+1+horizon
    return trades

def summarize(trades,cost):
    vals=[t["gross_return"]*10000-cost for t in trades]
    if not vals: return {"n":0,"mean_net_bps":None,"median_net_bps":None,"win_rate_net_pct":None,"profit_factor_net":None}
    wins=[v for v in vals if v>0]; losses=[v for v in vals if v<0]
    return {"n":len(vals),"mean_net_bps":statistics.fmean(vals),"median_net_bps":statistics.median(vals),
        "win_rate_net_pct":statistics.fmean(v>0 for v in vals)*100,
        "profit_factor_net":sum(wins)/abs(sum(losses)) if losses else (None if wins else 0.0)}

def breadth_stats(trades,cost=30):
    by=defaultdict(list)
    for t in trades: by[t["symbol"]].append(t)
    eligible={s:summarize(ts,cost) for s,ts in by.items() if len(ts)>=5}
    return {"symbols_with_at_least_5_trades":len(eligible),
        "positive_symbols":sum(x["mean_net_bps"]>0 for x in eligible.values()),
        "by_symbol_at_30bps":{s:summarize(ts,30) for s,ts in by.items()}}

def audit(trades):
    out={}
    for period,(start,end) in PERIODS.items():
        selected=[t for t in trades if t["signal_date"]>=start and (end is None or t["exit_date"]<=end)]
        out[period]={"by_cost_bps":{str(c):summarize(selected,c) for c in COSTS},
                     "symbol_breadth_at_30bps":breadth_stats(selected,30)}
    return out

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    dates,proxy,breadth,counts=build_market_series(histories)
    signals=detect_signals(dates,proxy,breadth)
    reports=[]
    for h in HORIZONS:
        trades=build_trades(histories,signals,h)
        reports.append({"holding_horizon_sessions":h,"strategies":{
            k:{"signal_events":len(signals[k]),"periods":audit(trades[k])} for k in STRATEGIES}})
    report={"run_date":date.today().isoformat(),"module":"Market Breadth Hypotheses Batch E04 v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,
        "market_proxy":{"definition":"cross-sectional median of available per-symbol daily close-to-close returns; not official MOEX index",
            "breadth_definition":"fraction of available symbols with positive daily close-to-close return",
            "minimum_symbols_per_date":MIN_CROSS_SECTION,"dates":len(dates),
            "median_symbols_per_date":statistics.median(counts.values()) if counts else None,
            "first_date":dates[0] if dates else None,"last_date":dates[-1] if dates else None},
        "hypotheses":{
            "E04A_breadth_thrust":"At close, breadth crosses from <=30% to >=70%, or >=70% to <=30%, within 1-3 union dates. Follow direction: LONG bullish thrust, SHORT bearish thrust.",
            "E04B_breadth_price_divergence":"At close, 20-date high in the cumulative market-proxy level with breadth <70% => SHORT reversal; 20-date low with breadth >30% => LONG reversal. The buffer thresholds define weak/non-confirming breadth; proxy is cross-sectional median, not official index."},
        "execution":"Signal known at close; enter next available instrument open; exit close after H instrument sessions; non-overlapping per instrument and strategy.",
        "cost_stress_round_trip_bps_per_trade":list(COSTS),"reports":reports,
        "limitations":["Market proxy is an equal-symbol cross-sectional median, not an official MOEX index; membership and availability vary.",
            "Breadth uses only symbols with valid adjacent daily closes; dates require at least 10 symbols.",
            "Calendar mapping is incomplete; union of available instrument dates is used and session alignment is not guaranteed.",
            "2026 is partial and not a blind independent test; exploratory multiple-testing risk remains.",
            "Flat costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.",
            "Trade-level conditional results are not portfolio CAGR or drawdown; no allocation or simultaneous capital constraint.",
            "39-equity universe may have survivorship bias; futures excluded. Research only; no broker access or live orders."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"market_breadth_batch_e04_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"instruments":coverage["instruments"],"market_series_dates":len(dates),
        "signal_events":{k:len(v) for k,v in signals.items()},
        "summary":[{"h":r["holding_horizon_sessions"],"strategies":{
            k:{p:v["periods"][p]["by_cost_bps"]["30"] for p in PERIODS}
            for k,v in r["strategies"].items()}} for r in reports]},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports")
    a=p.parse_args(); run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__": main()
