#!/usr/bin/env python3
"""Frozen E01 large-gap fade robustness audit. Research only; no live trading."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.price_prediction_engine import load_data
    from scripts.overnight_gap_intraday_batch_e01_e02 import number, quantile, trade_summary, PERIODS
except ModuleNotFoundError:
    from price_prediction_engine import load_data
    from overnight_gap_intraday_batch_e01_e02 import number, quantile, trade_summary, PERIODS

COSTS=(10,20,30,50,75,100)
HORIZON=1
MIN_TRAIN_GAPS_PER_SYMBOL=100

def build_items(histories):
    out={}
    train_gaps=defaultdict(list)
    for symbol,rows in histories.items():
        items=[]
        for i,row in enumerate(rows):
            o=number(row,"open"); c=number(row,"close")
            prev=number(rows[i-1],"close") if i else None
            if o is None or c is None or prev is None or min(o,c,prev)<=0:
                items.append(None); continue
            gap=o/prev-1
            base=number(rows[i-6],"close") if i>=6 else None
            trend=prev/base-1 if base and base>0 else None
            item={"date":row["date"],"open":o,"close":c,"gap":gap,"trend":trend}
            items.append(item)
            if row["date"]<="2024-12-31": train_gaps[symbol].append(abs(gap))
        out[symbol]=items
    pooled=[v for vals in train_gaps.values() for v in vals]
    thresholds={"pooled_q80":quantile(pooled,.8)}
    per_symbol={}
    for symbol,vals in train_gaps.items():
        if len(vals)>=MIN_TRAIN_GAPS_PER_SYMBOL:
            per_symbol[symbol]=quantile(vals,.8)
    return out,thresholds,per_symbol,{s:len(v) for s,v in train_gaps.items()},len(pooled)

def make_trades(items_by_symbol,thresholds,threshold_mode,entry_mode):
    trades=[]
    for symbol,rows in items_by_symbol.items():
        threshold=thresholds.get(symbol) if threshold_mode=="per_symbol" else thresholds["pooled_q80"]
        if threshold is None: continue
        next_free=0
        for i,item in enumerate(rows):
            if item is None or item["trend"] is None or abs(item["gap"])<threshold: continue
            direction=-1 if item["gap"]>0 else 1
            if i<next_free: continue
            if entry_mode=="opening_price_baseline":
                entry_i=i; entry_px=item["open"]; exit_i=i
                exit_px=item["close"]
            elif entry_mode=="signal_close":
                entry_i=i; entry_px=item["close"]; exit_i=i+HORIZON
                if exit_i>=len(rows) or rows[exit_i] is None: continue
                exit_px=rows[exit_i]["close"]
            elif entry_mode=="next_open":
                entry_i=i+1; exit_i=i+HORIZON
                if exit_i>=len(rows) or rows[entry_i] is None or rows[exit_i] is None: continue
                entry_px=rows[entry_i]["open"]; exit_px=rows[exit_i]["close"]
            else: raise ValueError(entry_mode)
            if entry_px<=0 or exit_px<=0: continue
            trades.append({"symbol":symbol,"signal_date":item["date"],
                "entry_date":rows[entry_i]["date"],"exit_date":rows[exit_i]["date"],
                "gross_return":(exit_px/entry_px-1)*direction,
                "direction":"LONG" if direction==1 else "SHORT","gap_pct":item["gap"]*100})
            next_free=i+1 if entry_mode=="opening_price_baseline" else i+2
    return trades

def split(trades,start,end):
    return [t for t in trades if t["signal_date"]>=start and (end is None or t["exit_date"]<=end)]

def audit(trades):
    out={}
    for period,(start,end) in PERIODS.items():
        ts=split(trades,start,end)
        by_symbol=defaultdict(list)
        for t in ts: by_symbol[t["symbol"]].append(t)
        symbols={s:{"n":len(v),"mean_net_bps_30":trade_summary(v,30)["mean_net_bps"],
                    "median_net_bps_30":trade_summary(v,30)["median_net_bps"]}
                 for s,v in by_symbol.items()}
        eligible=[v for v in symbols.values() if v["n"]>=10]
        gross_positive=sum(max(0,t["gross_return"]*10000) for t in ts)
        top5=sum(sorted((max(0,t["gross_return"]*10000) for t in ts),reverse=True)[:5])
        out[period]={"costs_bps":{str(c):trade_summary(ts,c) for c in COSTS},
            "symbol_breadth_min_10_trades":{"eligible":len(eligible),
                "positive":sum(x["mean_net_bps_30"]>0 for x in eligible)},
            "top5_share_positive_gross_pnl_pct":top5/gross_positive*100 if gross_positive else None,
            "by_symbol":symbols}
    return out

def leave_one_out(trades):
    out={}
    for symbol in sorted({t["symbol"] for t in trades}):
        rest=[t for t in trades if t["symbol"]!=symbol]
        for period,(start,end) in PERIODS.items():
            ts=split(rest,start,end)
            out.setdefault(period,{})[symbol]=trade_summary(ts,30)
    return out

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    calendar=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(calendar.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=calendar.get("unmapped_calendar_dates",0)
    items,pooled_threshold,per_symbol_thresholds,train_counts,total_train=build_items(histories)
    results={}
    for threshold_mode,thresholds in (("pooled",pooled_threshold),("per_symbol",per_symbol_thresholds)):
        results[threshold_mode]={}
        for entry_mode in ("opening_price_baseline","signal_close","next_open"):
            trades=make_trades(items,thresholds,threshold_mode,entry_mode)
            results[threshold_mode][entry_mode]={"total_trades":len(trades),
                "periods":audit(trades),"leave_one_symbol_out":leave_one_out(trades)}
    report={"run_date":date.today().isoformat(),"module":"Frozen E01 H1 robustness audit v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "candidate":"large absolute overnight gap (training q80), fade the gap, H1",
        "data_source":"existing persisted MOEX daily equities snapshot; no new candle downloads",
        "universe":coverage,"training_thresholds":{"pooled_abs_gap_q80_pct":pooled_threshold["pooled_q80"]*100,
            "pooled_train_observations":total_train,"per_symbol_threshold_min_train_observations":MIN_TRAIN_GAPS_PER_SYMBOL,
            "per_symbol_thresholds_pct":{s:v*100 for s,v in per_symbol_thresholds.items()},
            "per_symbol_train_observation_counts":train_counts},
        "execution_modes":{"opening_price_baseline":"Assumed entry at open and exit same-day close; optimistic reference only because gap is observed at open.",
            "signal_close":"Gap signal observed at open; wait until signal-day close to enter; exit at next available session close.",
            "next_open":"Gap signal observed at open; wait until next available session open to enter; exit that session close."},
        "costs_bps_per_round_trip":list(COSTS),"results":results,
        "limitations":["Daily OHLC cannot determine exact time gap threshold becomes known or execution price after observation.",
            "Signal-close and next-open are delayed-entry sensitivities, not tick-accurate fills.",
            "Per-symbol thresholds are fitted only on data through 2024-12-31; symbols with fewer than 100 training gaps are excluded from that variant.",
            "2026 partial is not a blind independent test; prior discovery creates selection and multiple-testing risk.",
            "Unmapped calendar dates remain; calendar quality limitations persist.",
            "Flat costs are assumptions; actual spreads, auction slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.",
            "Trade statistics are not portfolio CAGR or drawdown; no allocation or concurrency model. Equities only; no futures.",
            "Research only: no broker access, live orders, capital allocation or position sizing."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"e01_h1_robustness_audit.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    compact={}
    for tm,variants in results.items():
        compact[tm]={}
        for em,detail in variants.items():
            compact[tm][em]={p:{str(c):v for c,v in data["costs_bps"].items()}
                for p,data in detail["periods"].items()}
    print(json.dumps({"pooled_threshold_pct":pooled_threshold["pooled_q80"]*100,
        "per_symbol_threshold_count":len(per_symbol_thresholds),"results":compact},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports")
    a=p.parse_args(); run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__": main()
