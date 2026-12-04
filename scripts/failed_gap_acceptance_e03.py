#!/usr/bin/env python3
"""E03 failed overnight-gap acceptance audit. Research only; delayed executable timing."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.price_prediction_engine import load_data
except ModuleNotFoundError:
    from price_prediction_engine import load_data

COSTS=(10,20,30)
HORIZONS=(1,3,5)
GAP_Q=.80
RETRACE_FRACTION=.50
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}

def num(row,key):
    try:
        x=float(row[key])
        return x if math.isfinite(x) else None
    except (KeyError,TypeError,ValueError):
        return None

def quantile(values,q):
    xs=sorted(values)
    if not xs: raise ValueError("No training gap observations")
    pos=(len(xs)-1)*q
    lo=int(math.floor(pos)); hi=int(math.ceil(pos))
    return xs[lo] if lo==hi else xs[lo]*(hi-pos)+xs[hi]*(pos-lo)

def prepare(histories):
    out={}; train_abs=[]
    for symbol,rows in histories.items():
        items=[]
        for i,row in enumerate(rows):
            op=num(row,"open"); close=num(row,"close")
            prev=num(rows[i-1],"close") if i else None
            if op is None or close is None or prev is None or min(op,close,prev)<=0:
                items.append(None); continue
            gap=op/prev-1
            if abs(gap)<1e-12:
                items.append(None); continue
            # Positive retracement means price moved against the opening gap.
            retrace=(op-close)/(op-prev)
            item={"date":row["date"],"open":op,"close":close,"prev_close":prev,
                  "gap":gap,"abs_gap":abs(gap),"gap_direction":"up" if gap>0 else "down",
                  "retrace_fraction":retrace,
                  "crossed_previous_close":close<=prev if gap>0 else close>=prev}
            items.append(item)
            if row["date"]<="2024-12-31": train_abs.append(abs(gap))
        out[symbol]=items
    threshold=quantile(train_abs,GAP_Q)
    return out,threshold,len(train_abs)

def classify(item,threshold):
    if item is None or "abs_gap" not in item or item["abs_gap"]<threshold: return None
    failed=item["retrace_fraction"]>=RETRACE_FRACTION
    crossed=item["crossed_previous_close"]
    if failed: return "failed_gap_50pct"
    return "ordinary_gap_control"

def build_trades(prepared,threshold,horizon,variant):
    """One event stream per symbol/horizon; signal close, enter next open, exit H sessions later."""
    trades=[]
    for symbol,rows in prepared.items():
        next_free=0
        for i,item in enumerate(rows):
            group=classify(item,threshold)
            if group is None or i<next_free: continue
            if variant=="crossed_previous_close":
                if group=="failed_gap_50pct":
                    if not item["crossed_previous_close"]: continue
                    group="failed_gap_crossed_prior_close"
                elif group!="ordinary_gap_control":
                    continue
            elif variant!="retrace_50pct":
                raise ValueError(f"Unknown variant: {variant}")
            if i+horizon>=len(rows): continue
            entry= num(rows[i+1] and {"open":rows[i+1].get("open")} or {},"open")
            exit_px=num(rows[i+horizon] or {},"close")
            if entry is None or exit_px is None or entry<=0 or exit_px<=0: continue
            # Fade: short an up-gap rejection, buy a down-gap rejection.
            direction=-1 if item["gap"]>0 else 1
            trades.append({"symbol":symbol,"signal_date":item["date"],
                "entry_date":rows[i+1]["date"],"exit_date":rows[i+horizon]["date"],
                "group":group,"gap_direction":item["gap_direction"],
                "direction":"SHORT" if direction<0 else "LONG",
                "gap_pct":item["gap"]*100,"retrace_fraction":item["retrace_fraction"],
                "crossed_previous_close":item["crossed_previous_close"],
                "gross_return":(exit_px/entry-1)*direction})
            next_free=i+horizon
    return trades

def summary(trades,cost):
    vals=[t["gross_return"]*10000-cost for t in trades]
    if not vals:
        return {"n":0,"mean_net_bps":None,"median_net_bps":None,
                "win_rate_net_pct":None,"profit_factor_net":None}
    wins=[x for x in vals if x>0]; losses=[x for x in vals if x<0]
    by=defaultdict(list)
    for t,x in zip(trades,vals): by[t["symbol"]].append(x)
    eligible=[v for v in by.values() if len(v)>=3]
    gross=[t["gross_return"]*10000 for t in trades]
    positive=sum(x for x in gross if x>0)
    top5=sum(sorted((x for x in gross if x>0),reverse=True)[:5])
    return {"n":len(vals),"mean_net_bps":statistics.fmean(vals),
        "median_net_bps":statistics.median(vals),
        "win_rate_net_pct":100*sum(x>0 for x in vals)/len(vals),
        "profit_factor_net":sum(wins)/abs(sum(losses)) if losses else (None if wins else 0.0),
        "symbols_with_at_least_3_trades":len(eligible),
        "positive_symbols_at_least_3_trades":sum(statistics.fmean(v)>0 for v in eligible),
        "top_5_winners_share_of_positive_gross_pnl_pct":top5/positive*100 if positive>0 else None}

def audit(trades):
    out={}
    for period,(start,end) in PERIODS.items():
        selected=[t for t in trades if t["signal_date"]>=start and
                  (end is None or t["exit_date"]<=end)]
        groups={}
        for group in ("failed_gap_50pct","failed_gap_crossed_prior_close","ordinary_gap_control"):
            gs=[t for t in selected if t["group"]==group]
            groups[group]={"by_cost_bps":{str(c):summary(gs,c) for c in COSTS},
                "by_gap_direction":{d:{str(c):summary([t for t in gs if t["gap_direction"]==d],c)
                    for c in COSTS} for d in ("up","down")}}
        for t in selected:
            pass
        out[period]=groups
    return out

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    prepared,gap_threshold,train_count=prepare(histories)
    reports=[]
    for h in HORIZONS:
        for variant in ("retrace_50pct","crossed_previous_close"):
            trades=build_trades(prepared,gap_threshold,h,variant)
            reports.append({"horizon_sessions":h,"rejection_definition":variant,
                "execution":"Signal after close; enter next available instrument open; exit close after H instrument sessions.",
                "results":audit(trades)})
    last=max((x["date"] for rows in prepared.values() for x in rows if x),default=None)
    report={"run_date":date.today().isoformat(),
        "module":"Failed Overnight Gap Acceptance E03 v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,
        "gap_threshold":{"absolute_gap_quantile":GAP_Q,"threshold_pct":gap_threshold*100,
            "fit_period":"train through 2024-12-31","train_observations":train_count},
        "event_definition":{"gap":"session open / previous instrument-session close - 1",
            "large_gap":"absolute gap at or above train-only q80",
            "50pct_rejection":"by the close, price has retraced at least 50% of the opening gap toward previous close",
            "strict_rejection":"by the close, price has crossed back through previous close",
            "control":"large gap with less than 50% retracement by close",
            "direction":"fade the gap: SHORT rejected up-gaps; LONG rejected down-gaps",
            "timing":"event is known only at close; entry at next available instrument-session open, never at the gap-day open",
            "exit":"close after H=1,3,5 instrument sessions from signal day",
            "overlap":"single event stream per symbol and horizon; skip any new gap event while prior event trade is open",
            "costs":"assumed round-trip 10/20/30 bps per trade; not measured execution costs"},
        "data_quality":{"last_candle_date":last,"symbols_loaded":len(histories),
            "invalid_or_duplicate_symbols_excluded_by_shared_loader":coverage.get("excluded",{}),
            "unmapped_calendar_dates":coverage.get("unmapped_calendar_dates")},
        "horizons_sessions":list(HORIZONS),"reports":reports,
        "limitations":["Daily OHLC cannot model opening-auction liquidity, intraday path, exact fills or next-open slippage.",
            "The 2026 period is partial and is not an untouched future holdout; this hypothesis family was chosen after broad exploration.",
            "Ordinary-gap controls are a diagnostic comparison, not a fully matched causal control; gap size and volatility distributions can differ.",
            "Calendar mapping is incomplete; instrument-session sequencing is based on persisted merged daily rows.",
            "Universe may have survivorship bias; no verified dividends/corporate actions, taxes, financing, borrow, spread or market impact.",
            "Flat costs are assumptions; short-side borrow and availability are not modelled.",
            "Trade expectancy is not portfolio CAGR; no allocation or concurrency model.",
            "Research only: no broker access, live orders, capital allocation or position sizing."],
        "decision":"exploratory falsification audit only; no strategy approval or 15% annualized portfolio claim"}
    out_dir.mkdir(parents=True,exist_ok=True)
    target=out_dir/"failed_gap_acceptance_e03_report.json"
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"instruments":coverage["instruments"],"gap_threshold_pct":gap_threshold*100,
        "summary":[{"h":r["horizon_sessions"],"definition":r["rejection_definition"],
            "2025":r["results"]["validation_2025"][("failed_gap_crossed_prior_close" if r["rejection_definition"]=="crossed_previous_close" else "failed_gap_50pct")]["by_cost_bps"]["30"],
            "2026_partial":r["results"]["test_2026_partial"][("failed_gap_crossed_prior_close" if r["rejection_definition"]=="crossed_previous_close" else "failed_gap_50pct")]["by_cost_bps"]["30"],
            "controls_2025":r["results"]["validation_2025"]["ordinary_gap_control"]["by_cost_bps"]["30"],
            "controls_2026":r["results"]["test_2026_partial"]["ordinary_gap_control"]["by_cost_bps"]["30"]}
            for r in reports]},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports/research")
    a=p.parse_args(); run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__": main()
