#!/usr/bin/env python3
"""Overnight gap and overnight/intraday decomposition hypotheses. Research only."""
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
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}
MIN_CROSS_SECTION=10
QUANTILE=.80

def number(row,key):
    try:
        x=float(row[key])
        return x if math.isfinite(x) else None
    except (KeyError,TypeError,ValueError):
        return None

def quantile(values,q):
    xs=sorted(values)
    if not xs: raise ValueError("No training gaps available to fit threshold")
    pos=(len(xs)-1)*q
    lo=int(math.floor(pos)); hi=int(math.ceil(pos))
    return xs[lo] if lo==hi else xs[lo]*(hi-pos)+xs[hi]*(pos-lo)

def prepare(histories):
    prepared={}
    train_abs_gaps=[]
    for symbol,rows in histories.items():
        out=[]
        for i,row in enumerate(rows):
            o=number(row,"open"); c=number(row,"close")
            prev=number(rows[i-1],"close") if i else None
            if o is None or c is None or o<=0 or c<=0 or prev is None or prev<=0:
                out.append(None); continue
            gap=o/prev-1
            prior=number(rows[i-1],"close")
            base=number(rows[i-6],"close") if i>=6 else None
            trend=prior/base-1 if base and base>0 else None
            item={"date":row["date"],"open":o,"close":c,"gap":gap,
                  "prior_trend_5":trend,"intraday_return":c/o-1}
            out.append(item)
            if row["date"]<="2024-12-31": train_abs_gaps.append(abs(gap))
        prepared[symbol]=out
    threshold=quantile(train_abs_gaps,QUANTILE)
    return prepared,threshold,len(train_abs_gaps)

def e01_trades(prepared,threshold,horizon):
    keys=("gap_with_trend_continuation","gap_with_trend_fade",
          "gap_against_trend_continuation","gap_against_trend_fade")
    result={k:[] for k in keys}
    for symbol,rows in prepared.items():
        next_free={k:0 for k in keys}
        for i,item in enumerate(rows):
            if item is None or abs(item["gap"])<threshold or item["prior_trend_5"] is None:
                continue
            if i+horizon>len(rows): continue
            exit_item=rows[i+horizon-1]
            if exit_item is None: continue
            gap_dir=1 if item["gap"]>0 else -1
            trend_dir=1 if item["prior_trend_5"]>0 else -1
            alignment="with_trend" if gap_dir==trend_dir else "against_trend"
            for mode in ("continuation","fade"):
                key=f"gap_{alignment}_{mode}"
                if i<next_free[key]: continue
                direction=gap_dir if mode=="continuation" else -gap_dir
                result[key].append({"symbol":symbol,"signal_date":item["date"],
                    "entry_date":item["date"],"exit_date":exit_item["date"],
                    "direction":"LONG" if direction==1 else "SHORT",
                    "gross_return":(exit_item["close"]/item["open"]-1)*direction,
                    "gap_pct":item["gap"]*100,"prior_trend_5_pct":item["prior_trend_5"]*100})
                next_free[key]=i+horizon
    return result

def cross_sectional_rank(rows_by_symbol,field,date_index):
    vals={}
    for symbol,rows in rows_by_symbol.items():
        if date_index>=len(rows): continue
        item=rows[date_index]
        if item is None or item.get(field) is None: continue
        vals[symbol]=item[field]
    if len(vals)<MIN_CROSS_SECTION: return None
    ordered=sorted(vals.items(),key=lambda z:(z[1],z[0]))
    n=max(1,int(len(ordered)*.2))
    return {"long":[s for s,_ in ordered[-n:]],"short":[s for s,_ in ordered[:n]],
            "cross_section_n":len(vals)}

def e02_cohorts(prepared,horizon,mode):
    """E02a: rank opening gaps, capture same-day intraday return.
       E02b: rank prior intraday returns at close, capture next-open onward."""
    by_symbol={s:{r["date"]:i for i,r in enumerate(rows) if r is not None}
               for s,rows in prepared.items()}
    dates=sorted(set().union(*(set(x) for x in by_symbol.values())))
    cohorts=[]
    for offset in range(5,len(dates)-horizon,horizon):
        signal_date=dates[offset]
        idxs={s:m[signal_date] for s,m in by_symbol.items() if signal_date in m}
        scores={}
        for symbol,i in idxs.items():
            item=prepared[symbol][i]
            if mode=="overnight_to_intraday":
                scores[symbol]=item["gap"]
            else:
                scores[symbol]=item["intraday_return"]
        if len(scores)<MIN_CROSS_SECTION: continue
        ordered=sorted(scores.items(),key=lambda z:(z[1],z[0]))
        n=max(1,int(len(ordered)*.2))
        long_symbols=[s for s,_ in ordered[-n:]]
        short_symbols=[s for s,_ in ordered[:n]]
        legs=[]
        for direction,symbols in ((1,long_symbols),(-1,short_symbols)):
            for symbol in symbols:
                i=idxs[symbol]
                rows=prepared[symbol]
                if mode=="overnight_to_intraday":
                    # Gap is known at open; opening price is the assumed fill.
                    entry_i=i
                else:
                    # Intraday return is known at close; enter next session open.
                    entry_i=i+1
                exit_i=entry_i+horizon-1
                if exit_i>=len(rows) or rows[entry_i] is None or rows[exit_i] is None:
                    continue
                entry=rows[entry_i]["open"]
                exit_px=rows[exit_i]["close"]
                legs.append({"symbol":symbol,"side":"LONG" if direction==1 else "SHORT",
                    "gross_return":(exit_px/entry-1)*direction,
                    "exit_date":rows[exit_i]["date"]})
        if legs:
            cohorts.append({"signal_date":signal_date,"cross_section_n":len(scores),
                "long_n":sum(x["side"]=="LONG" for x in legs),
                "short_n":sum(x["side"]=="SHORT" for x in legs),"legs":legs})
    return cohorts

def trade_summary(trades,cost):
    vals=[t["gross_return"]*10000-cost for t in trades]
    if not vals:
        return {"n":0,"mean_net_bps":None,"median_net_bps":None,"win_rate_net_pct":None,"profit_factor_net":None}
    wins=[v for v in vals if v>0]; losses=[v for v in vals if v<0]
    return {"n":len(vals),"mean_net_bps":statistics.fmean(vals),
        "median_net_bps":statistics.median(vals),
        "win_rate_net_pct":statistics.fmean(v>0 for v in vals)*100,
        "profit_factor_net":sum(wins)/abs(sum(losses)) if losses else (None if wins else 0.0)}

def split_trades(trades,start,end):
    return [t for t in trades if t["signal_date"]>=start and (end is None or t["exit_date"]<=end)]

def trade_audit(trades):
    out={}
    for period,(start,end) in PERIODS.items():
        selected=split_trades(trades,start,end)
        by_symbol=defaultdict(list)
        for trade in selected: by_symbol[trade["symbol"]].append(trade)
        symbol_stats={s:trade_summary(ts,30) for s,ts in by_symbol.items()}
        eligible=[v for v in symbol_stats.values() if v["n"]>=10]
        gross=[t["gross_return"]*10000 for t in selected]
        positive=sum(v for v in gross if v>0)
        top5=sum(sorted((v for v in gross if v>0),reverse=True)[:5])
        out[period]={"by_cost_bps":{str(cost):trade_summary(selected,cost) for cost in COSTS},
            "symbol_breadth_at_30bps":{"symbols_with_at_least_10_trades":len(eligible),
                "positive_symbols":sum(v["mean_net_bps"]>0 for v in eligible)},
            "top_5_winners_share_of_positive_gross_pnl_pct":top5/positive*100 if positive>0 else None,
            "by_symbol_at_30bps":symbol_stats}
    return out

def cohort_audit(cohorts):
    out={}
    for period,(start,end) in PERIODS.items():
        selected=[]
        for c in cohorts:
            if c["signal_date"]<start: continue
            if end is not None and max(x["exit_date"] for x in c["legs"])>end: continue
            if c["legs"]: selected.append(c)
        pstats={}
        for cost in COSTS:
            leg_returns=[]; long_returns=[]; short_returns=[]; spreads=[]
            for c in selected:
                longs=[x["gross_return"]*10000-cost for x in c["legs"] if x["side"]=="LONG"]
                shorts=[-x["gross_return"]*10000-cost for x in c["legs"] if x["side"]=="SHORT"]
                if not longs or not shorts: continue
                long_returns.extend(longs); short_returns.extend(shorts)
                leg_returns.extend(longs+shorts)
                spreads.append(statistics.fmean(longs+shorts))
            pstats[str(cost)]={"cohorts":len(spreads),
                "long_leg_mean_net_bps":statistics.fmean(long_returns) if long_returns else None,
                "short_leg_mean_net_bps":statistics.fmean(short_returns) if short_returns else None,
                "long_short_pair_mean_net_bps":statistics.fmean(spreads) if spreads else None,
                "positive_cohort_pct":statistics.fmean(x>0 for x in spreads)*100 if spreads else None,
                "median_cohort_net_bps":statistics.median(spreads) if spreads else None}
        out[period]={"by_cost_bps":pstats}
    return out

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    calendar=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(calendar.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=calendar.get("unmapped_calendar_dates",0)
    prepared,gap_threshold,train_gap_count=prepare(histories)
    e01=[]; e02=[]
    for h in HORIZONS:
        e01_groups=e01_trades(prepared,gap_threshold,h)
        e01_groups["gap_fade_all"]=e01_groups["gap_with_trend_fade"]+e01_groups["gap_against_trend_fade"]
        e01_groups["gap_continuation_all"]=e01_groups["gap_with_trend_continuation"]+e01_groups["gap_against_trend_continuation"]
        for key,trades in e01_groups.items():
            e01.append({"horizon_sessions":h,"hypothesis":key,"results":trade_audit(trades)})
        for mode in ("overnight_to_intraday","intraday_to_forward"):
            cohorts=e02_cohorts(prepared,h,mode)
            e02.append({"horizon_sessions":h,"hypothesis":mode,"results":cohort_audit(cohorts)})
    report={"run_date":date.today().isoformat(),"module":"Overnight Gap and Intraday Decomposition Batch E01-E02 v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,"gap_threshold":{"quantile":QUANTILE,"absolute_gap_threshold_pct":gap_threshold*100,
            "fit_period":"train through 2024-12-31","train_gap_observations":train_gap_count},
        "E01_method":{"definition":"absolute overnight gap (open / previous close - 1) at or above train-only q80; prior trend is previous close versus close five sessions earlier.",
            "four_cells":["gap_with_trend_continuation","gap_with_trend_fade",
                "gap_against_trend_continuation","gap_against_trend_fade"],
            "execution":"Assumed entry at session open after observing the gap; exit at close after H sessions. Open execution is approximate and opening-auction slippage is not measured."},
        "E02_method":{"definition":"Cross-sectional top/bottom quintiles among at least 10 available instruments; every H union-calendar dates to avoid overlapping cohorts.",
            "overnight_to_intraday":"Rank opening gaps at the open; assume entry at open and exit at close after H sessions. H=1 isolates same-day intraday response.",
            "intraday_to_forward":"Rank close/open returns at close; enter next available session open and exit after H instrument sessions.",
            "basket":"Equal-weighted LONG top quintile and SHORT bottom quintile; pair return is the mean of both signed legs after costs."},
        "horizons_sessions":list(HORIZONS),"cost_stress_round_trip_bps_per_leg":list(COSTS),
        "E01_results":e01,"E02_results":e02,
        "limitations":["Snapshot is equities only; no futures; survivorship bias may remain.",
            "Calendar mapping is incomplete and union of instrument dates is used.",
            "2026 is partial and is not a blind independent test; multiple hypotheses/horizons create selection risk.",
            "Opening prices are not guaranteed executable after the gap is observed; spread, auction slippage and market impact are not measured.",
            "Flat costs are assumptions; financing, borrow, dividends, corporate actions and taxes are not fully modelled.",
            "E02 is a cross-sectional research basket, not a fully modelled portfolio; no portfolio CAGR or drawdown is claimed.",
            "Research only: no broker access, live orders, capital allocation or position sizing."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"overnight_gap_intraday_batch_e01_e02.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"instruments":coverage["instruments"],"gap_threshold_pct":gap_threshold*100,
        "E01_30bps":[{"h":x["horizon_sessions"],"cell":x["hypothesis"],
            "validation":x["results"]["validation_2025"]["by_cost_bps"]["30"],
            "test":x["results"]["test_2026_partial"]["by_cost_bps"]["30"]} for x in e01],
        "E02_30bps":[{"h":x["horizon_sessions"],"mode":x["hypothesis"],
            "validation":x["results"]["validation_2025"]["by_cost_bps"]["30"],
            "test":x["results"]["test_2026_partial"]["by_cost_bps"]["30"]} for x in e02]},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports")
    a=p.parse_args(); run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__": main()
