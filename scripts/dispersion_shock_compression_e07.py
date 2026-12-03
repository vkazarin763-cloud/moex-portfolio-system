#!/usr/bin/env python3
"""E07 cross-sectional dispersion shock followed by compression; research only."""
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
MOMENTUM_LOOKBACK=5
SHOCK_QUANTILE=0.80
COMPRESSION_RATIO=0.75
TOP_BOTTOM_FRACTION=0.20
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}
VARIANTS=("E07_reversal","E07_continuation")

def val(row,key):
    try:
        x=float(row[key])
        return x if math.isfinite(x) else None
    except (KeyError,TypeError,ValueError):
        return None

def build_panel(histories):
    date_maps={s:{r["date"]:i for i,r in enumerate(rows)} for s,rows in histories.items()}
    dates=sorted(set().union(*(set(m) for m in date_maps.values())))
    daily={}
    for d in dates:
        rets={}
        for s,rows in histories.items():
            i=date_maps[s].get(d)
            if i is None or i<1: continue
            c,p=val(rows[i],"close"),val(rows[i-1],"close")
            if c is not None and p is not None and c>0 and p>0:
                rets[s]=c/p-1
        if len(rets)>=MIN_CROSS_SECTION:
            xs=list(rets.values())
            q1,q3=statistics.quantiles(xs,n=4,method="inclusive")[0],statistics.quantiles(xs,n=4,method="inclusive")[2]
            daily[d]={"returns":rets,"n":len(rets),"dispersion_iqr":q3-q1,
                      "market_median_return":statistics.median(xs)}
    return dates,date_maps,daily

def fit_threshold(dates,daily):
    train=[daily[d]["dispersion_iqr"] for d in dates if d in daily and d<="2024-12-31"]
    if len(train)<100: raise SystemExit(f"Too few train dispersion observations: {len(train)}")
    return {"shock_dispersion_iqr_q80_train":statistics.quantiles(train,n=100,method="inclusive")[79],
            "train_observations":len(train)}

def detect_events(dates,daily,threshold):
    events=[]
    for j in range(LOOKBACK+1,len(dates)):
        prev_date,signal_date=dates[j-1],dates[j]
        if prev_date not in daily or signal_date not in daily: continue
        prior=[daily[dates[k]]["dispersion_iqr"] for k in range(j-LOOKBACK,j)
               if dates[k] in daily]
        if len(prior)<15: continue
        shock=daily[prev_date]["dispersion_iqr"]
        compressed=daily[signal_date]["dispersion_iqr"]
        if shock<threshold["shock_dispersion_iqr_q80_train"]: continue
        if compressed>COMPRESSION_RATIO*shock: continue
        if compressed>=statistics.median(prior): continue
        events.append({"signal_date":signal_date,"shock_date":prev_date,
            "shock_dispersion_iqr":shock,"compressed_dispersion_iqr":compressed,
            "compression_ratio":compressed/shock,
            "cross_section_n":daily[signal_date]["n"],
            "market_proxy_return":daily[signal_date]["market_median_return"]})
    return events

def rank_symbols(histories,date_maps,signal_date):
    scores={}
    for s,rows in histories.items():
        i=date_maps[s].get(signal_date)
        if i is None or i<MOMENTUM_LOOKBACK: continue
        now,past=val(rows[i],"close"),val(rows[i-MOMENTUM_LOOKBACK],"close")
        if now is not None and past is not None and now>0 and past>0:
            scores[s]=now/past-1
    if len(scores)<MIN_CROSS_SECTION: return None
    ordered=sorted(scores.items(),key=lambda x:(x[1],x[0]))
    n=max(1,int(len(ordered)*TOP_BOTTOM_FRACTION))
    return {"bottom":[s for s,_ in ordered[:n]],"top":[s for s,_ in ordered[-n:]],
            "cross_section_n":len(scores)}

def build_cohorts(histories,date_maps,dates,events,horizon):
    result=[]
    event_by_date={e["signal_date"]:e for e in events}
    next_free=0
    for j,d in enumerate(dates):
        if j<next_free or d not in event_by_date: continue
        ranking=rank_symbols(histories,date_maps,d)
        if ranking is None: continue
        legs={k:[] for k in ("long_weak","short_strong","long_strong","short_weak")}
        selected={"long_weak":(ranking["bottom"],1),
                  "short_strong":(ranking["top"],-1),
                  "long_strong":(ranking["top"],1),
                  "short_weak":(ranking["bottom"],-1)}
        for leg,(symbols,direction) in selected.items():
            for s in symbols:
                rows=histories[s]; i=date_maps[s].get(d)
                if i is None or i+1+horizon>=len(rows): continue
                entry,exit_px=val(rows[i+1],"open"),val(rows[i+horizon],"close")
                if entry is None or exit_px is None or entry<=0 or exit_px<=0: continue
                legs[leg].append({"symbol":s,"direction":"LONG" if direction>0 else "SHORT",
                    "entry_date":rows[i+1]["date"],"exit_date":rows[i+horizon]["date"],
                    "gross_return":(exit_px/entry-1)*direction})
        if legs["long_weak"] and legs["short_strong"] and legs["long_strong"] and legs["short_weak"]:
            result.append({"signal_date":d,"event":event_by_date[d],"ranking_n":ranking["cross_section_n"],"legs":legs})
            next_free=j+horizon
    return result

def leg_stats(trades,cost):
    vals=[t["gross_return"]*10000-cost for t in trades]
    if not vals: return {"n":0,"mean_net_bps":None,"median_net_bps":None,
        "win_rate_net_pct":None,"profit_factor_net":None}
    wins=[v for v in vals if v>0]; losses=[v for v in vals if v<0]
    return {"n":len(vals),"mean_net_bps":statistics.fmean(vals),
        "median_net_bps":statistics.median(vals),
        "win_rate_net_pct":statistics.fmean(v>0 for v in vals)*100,
        "profit_factor_net":sum(wins)/abs(sum(losses)) if losses else (None if wins else 0.0)}

def paired_stats(cohorts,cost,long_leg,short_leg):
    vals=[]
    for c in cohorts:
        lr=statistics.fmean(t["gross_return"] for t in c["legs"][long_leg])
        sr=statistics.fmean(t["gross_return"] for t in c["legs"][short_leg])
        vals.append((lr+sr)*0.5*10000-cost)
    return {"n_cohorts":len(vals),"mean_net_bps":statistics.fmean(vals) if vals else None,
        "median_net_bps":statistics.median(vals) if vals else None,
        "positive_cohort_pct":statistics.fmean(v>0 for v in vals)*100 if vals else None}

def period_cohorts(cohorts,start,end):
    selected=[]
    for c in cohorts:
        ts=[t for leg in c["legs"].values() for t in leg]
        if c["signal_date"]>=start and (end is None or max(t["exit_date"] for t in ts)<=end):
            selected.append(c)
    return selected

def breadth(trades):
    by=defaultdict(list)
    for t in trades: by[t["symbol"]].append(t)
    eligible=[leg_stats(ts,30) for ts in by.values() if len(ts)>=3]
    return {"symbols_with_at_least_3_trades":len(eligible),
            "positive_symbols":sum(x["mean_net_bps"]>0 for x in eligible)}

def audit(cohorts):
    out={}
    for period,(start,end) in PERIODS.items():
        cs=period_cohorts(cohorts,start,end)
        out[period]={"by_cost_bps":{},"symbol_breadth_at_30bps":{}}
        for cost in COSTS:
            out[period]["by_cost_bps"][str(cost)]={
                "reversal_long_weak_short_strong":paired_stats(cs,cost,"long_weak","short_strong"),
                "continuation_long_strong_short_weak":paired_stats(cs,cost,"long_strong","short_weak"),
                "reversal_long_leg":leg_stats([t for c in cs for t in c["legs"]["long_weak"]],cost),
                "reversal_short_leg":leg_stats([t for c in cs for t in c["legs"]["short_strong"]],cost)}
        out[period]["symbol_breadth_at_30bps"]={
            "reversal_long_weak":breadth([t for c in cs for t in c["legs"]["long_weak"]]),
            "reversal_short_strong":breadth([t for c in cs for t in c["legs"]["short_strong"]]),
            "continuation_long_strong":breadth([t for c in cs for t in c["legs"]["long_strong"]]),
            "continuation_short_weak":breadth([t for c in cs for t in c["legs"]["short_weak"]])}
        out[period]["event_count"]=len(cs)
    return out

def market_forward(dates,daily,horizon):
    out=[]
    for j,d in enumerate(dates):
        if d not in daily or j+horizon>=len(dates): continue
        future=[daily.get(dates[k]) for k in range(j+1,j+horizon+1)]
        future=[x for x in future if x is not None]
        if len(future)<horizon: continue
        rets=[x["market_median_return"] for x in future]
        out.append({"signal_date":d,"horizon_return_pct":(math.prod(1+x for x in rets)-1)*100,
                    "future_daily_vol_pct":statistics.pstdev(rets)*100 if len(rets)>1 else None,
                    "future_mean_abs_dispersion_pct":statistics.fmean(x["dispersion_iqr"] for x in future)*100})
    return {x["signal_date"]:x for x in out}

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    dates,date_maps,daily=build_panel(histories)
    threshold=fit_threshold(dates,daily)
    events=detect_events(dates,daily,threshold)
    reports=[]
    for h in HORIZONS:
        cohorts=build_cohorts(histories,date_maps,dates,events,h)
        future=market_forward(dates,daily,h)
        market={}
        for period,(start,end) in PERIODS.items():
            rows=[future[c["signal_date"]] for c in cohorts if c["signal_date"]>=start and
                  (end is None or c["signal_date"]<=end) and c["signal_date"] in future]
            market[period]={"n":len(rows),
                "mean_forward_market_proxy_return_pct":statistics.fmean(x["horizon_return_pct"] for x in rows) if rows else None,
                "median_forward_market_proxy_return_pct":statistics.median(x["horizon_return_pct"] for x in rows) if rows else None,
                "mean_future_daily_market_proxy_vol_pct":statistics.fmean(x["future_daily_vol_pct"] for x in rows) if rows else None,
                "mean_future_cross_sectional_dispersion_iqr_pct":statistics.fmean(x["future_mean_abs_dispersion_pct"] for x in rows) if rows else None}
        reports.append({"horizon_sessions":h,"cohort_results":audit(cohorts),
            "market_outcomes_after_compression":market})
    quality={"panel_dates_with_minimum_cross_section":len(daily),
        "min_cross_section":min(x["n"] for x in daily.values()),
        "median_cross_section":statistics.median(x["n"] for x in daily.values()),
        "max_cross_section":max(x["n"] for x in daily.values()),
        "first_panel_date":min(daily) if daily else None,"last_panel_date":max(daily) if daily else None}
    report={"run_date":date.today().isoformat(),"module":"Cross-sectional Dispersion Shock-Compression Batch E07 v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,"panel_quality":quality,"thresholds":threshold,
        "event_definition":{"dispersion":"cross-sectional interquartile range (Q75-Q25) of same-date close-to-close returns; minimum 10 valid symbols",
            "shock":"previous union-calendar date dispersion at or above training-only 80th percentile",
            "compression":"current dispersion <=75% of prior shock dispersion and below median of up to previous 20 eligible panel dates; at least 15 prior observations",
            "signal_timing":"after close on compression date; signal uses only current and past data",
            "leadership":"rank eligible symbols by trailing 5-instrument-session close-to-close return ending at signal close; bottom/top 20%",
            "reversal":"LONG bottom quintile, SHORT top quintile",
            "continuation":"LONG top quintile, SHORT bottom quintile",
            "execution":"next available instrument open; exit close after H=1/3/5/10 instrument sessions",
            "overlap":"event cohorts spaced by at least H union-calendar dates; only cohorts with all four legs represented are retained",
            "paired_cost":"50/50 equal-weighted long and short legs; deduct one round-trip cost per unit portfolio exposure"},
        "cost_stress_round_trip_bps_per_leg":list(COSTS),
        "reports":reports,
        "limitations":["Market proxy is median return of available equities, not official MOEX index; panel membership varies and minimum cross-section is 10.",
            "Union-calendar dates can mix non-identical instrument sessions; calendar mapping is incomplete.",
            "2026 is partial and not a blind independent test; multiple-testing risk remains.",
            "No matched-control comparison in this first audit; dispersion compression may proxy for market volatility, liquidity or calendar effects.",
            "Next-open fills and flat costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.",
            "39-equity universe may have survivorship bias; futures excluded.",
            "Cohort expectancy is not portfolio CAGR/drawdown; no allocation, concurrency or capital-constraint model.",
            "Research only; no broker access, live orders, allocation or position sizing."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"dispersion_shock_compression_e07_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"thresholds":threshold,"panel_quality":quality,"events":len(events),
        "results":[{"h":r["horizon_sessions"],"cohorts":r["cohort_results"],"market":r["market_outcomes_after_compression"]} for r in reports]},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",type=Path,default=Path("reports/multi_timeframe_candles"))
    p.add_argument("--calendar",type=Path,default=Path("reports/moex_stock_calendar.json"))
    p.add_argument("--out-dir",type=Path,default=Path("reports/research"))
    a=p.parse_args(); run(a.data_dir,a.calendar,a.out_dir)
if __name__=="__main__": main()
