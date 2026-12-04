#!/usr/bin/env python3
"""E07 H5 matched-control audit. Read-only research; no live trading."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.dispersion_shock_compression_e07 import (
        load_data, build_panel, fit_threshold, detect_events, rank_symbols,
        val, PERIODS, MIN_CROSS_SECTION, LOOKBACK, COMPRESSION_RATIO,
        TOP_BOTTOM_FRACTION,
    )
except ModuleNotFoundError:
    from dispersion_shock_compression_e07 import (
        load_data, build_panel, fit_threshold, detect_events, rank_symbols,
        val, PERIODS, MIN_CROSS_SECTION, LOOKBACK, COMPRESSION_RATIO,
        TOP_BOTTOM_FRACTION,
    )

HORIZON=5
COSTS=(10,20,30)
MATCHES_PER_EVENT=1
FEATURES=("market_vol20","market_return20","current_dispersion")
MAX_DISTANCE=3.0

def panel_features(dates,daily):
    out={}
    for i,d in enumerate(dates):
        if d not in daily or i<20: continue
        prior=[daily.get(dates[k]) for k in range(i-20,i)]
        if any(x is None for x in prior): continue
        rets=[x["market_median_return"] for x in prior]
        out[d]={"market_vol20":statistics.pstdev(rets),
                "market_return20":math.prod(1+x for x in rets)-1,
                "current_dispersion":daily[d]["dispersion_iqr"],
                "dispersion_median20":statistics.median(x["dispersion_iqr"] for x in prior),
                "cross_section_n":daily[d]["n"]}
    return out

def candidates(dates,daily,threshold,events):
    event_dates={x["signal_date"] for x in events}
    event_by_date={x["signal_date"]:x for x in events}
    shock_only=[]; ordinary=[]
    shock_level=threshold["shock_dispersion_iqr_q80_train"]
    for i in range(LOOKBACK+1,len(dates)):
        prev,d=dates[i-1],dates[i]
        if prev not in daily or d not in daily: continue
        prior=[daily[dates[k]]["dispersion_iqr"] for k in range(i-LOOKBACK,i) if dates[k] in daily]
        if len(prior)<15: continue
        shock=daily[prev]["dispersion_iqr"]>=shock_level
        compressed=(daily[d]["dispersion_iqr"]<=COMPRESSION_RATIO*daily[prev]["dispersion_iqr"]
                    and daily[d]["dispersion_iqr"]<statistics.median(prior))
        if d in event_dates: continue
        if shock and not compressed: shock_only.append(d)
        elif not shock: ordinary.append(d)
    return event_by_date,shock_only,ordinary

def make_outcome(histories,date_maps,d,rankings):
    ranking=rank_symbols(histories,date_maps,d)
    if ranking is None: return None
    legs={}
    for leg,symbols,direction in (
        ("long_weak",ranking["bottom"],1),("short_strong",ranking["top"],-1)):
        trades=[]
        for s in symbols:
            rows=histories[s]; i=date_maps[s].get(d)
            if i is None or i+1+HORIZON>=len(rows): continue
            entry,exit_px=val(rows[i+1],"open"),val(rows[i+HORIZON],"close")
            if entry is None or exit_px is None or entry<=0 or exit_px<=0: continue
            trades.append({"symbol":s,"gross_return":(exit_px/entry-1)*direction,
                           "exit_date":rows[i+HORIZON]["date"]})
        if not trades: return None
        legs[leg]=trades
    exit_date=max(t["exit_date"] for leg in legs.values() for t in leg)
    if period(d)!=period(exit_date): return None
    paired=(statistics.fmean(t["gross_return"] for t in legs["long_weak"])+
            statistics.fmean(t["gross_return"] for t in legs["short_strong"]))*0.5
    return {"signal_date":d,"exit_date":exit_date,"gross_paired_return":paired,
            "long_weak":legs["long_weak"],"short_strong":legs["short_strong"]}

def fit_scales(features,dates):
    vals={k:[features[d][k] for d in dates if d in features and d<="2024-12-31"] for k in FEATURES}
    out={}
    for k,xs in vals.items():
        med=statistics.median(xs)
        mad=statistics.median(abs(x-med) for x in xs)
        scale=1.4826*mad
        if scale<=1e-12: scale=statistics.pstdev(xs) or 1.0
        out[k]={"median":med,"scale":scale}
    return out

def distance(a,b,scales):
    return math.sqrt(statistics.fmean(((a[k]-b[k])/scales[k]["scale"])**2 for k in FEATURES))

def period(d):
    for name,(start,end) in PERIODS.items():
        if d>=start and (end is None or d<=end): return name
    return None

def matched_pairs(treatments,controls,features,scales,outcomes,used,date_indices):
    pairs=[]
    for d in treatments:
        if d not in features or d not in outcomes: continue
        options=[]
        for c in controls:
            if c in used or c not in features or c not in outcomes: continue
            if any(abs(date_indices[c]-date_indices[u]) < HORIZON for u in used): continue
            if period(c)!=period(d): continue
            dist=distance(features[d],features[c],scales)
            if dist<=MAX_DISTANCE: options.append((dist,c))
        if not options: continue
        options.sort()
        chosen=options[0][1]
        pairs.append({"treated_date":d,"control_date":chosen,
                      "distance":options[0][0],
                      "treated_gross_bps":outcomes[d]["gross_paired_return"]*10000,
                      "control_gross_bps":outcomes[chosen]["gross_paired_return"]*10000,
                      "difference_gross_bps":(outcomes[d]["gross_paired_return"]-
                                               outcomes[chosen]["gross_paired_return"])*10000})
        used.add(chosen)
    return pairs

def summarize(pairs,cost):
    xs=[p["difference_gross_bps"] for p in pairs]
    net=[x for x in xs] # identical paired spread cost cancels in treatment-control difference
    return {"matched_pairs":len(xs),"mean_treatment_minus_control_bps":statistics.fmean(net) if net else None,
            "median_treatment_minus_control_bps":statistics.median(net) if net else None,
            "positive_difference_pct":statistics.fmean(x>0 for x in net)*100 if net else None,
            "mean_treatment_gross_bps":statistics.fmean(p["treated_gross_bps"] for p in pairs) if pairs else None,
            "mean_control_gross_bps":statistics.fmean(p["control_gross_bps"] for p in pairs) if pairs else None,
            "cost_bps_per_round_trip_per_leg":cost,
            "cost_adjusted_treatment_mean_bps":statistics.fmean(p["treated_gross_bps"] for p in pairs)-cost if pairs else None,
            "cost_adjusted_control_mean_bps":statistics.fmean(p["control_gross_bps"] for p in pairs)-cost if pairs else None,
            "incremental_difference_after_equal_costs_bps":statistics.fmean(net) if net else None}

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    dates,date_maps,daily=build_panel(histories)
    threshold=fit_threshold(dates,daily)
    events=detect_events(dates,daily,threshold)
    feat=panel_features(dates,daily)
    event_by_date,shock_only,ordinary=candidates(dates,daily,threshold,events)
    event_dates=sorted(event_by_date)
    # Restrict the primary treatment to the frozen H5 non-overlap schedule used in E07.
    treatments=[]; next_free=0
    date_index={d:i for i,d in enumerate(dates)}
    for d in event_dates:
        i=date_index[d]
        if i>=next_free:
            treatments.append(d); next_free=i+HORIZON
    candidate_dates=sorted(set(treatments+shock_only+ordinary))
    outcomes={}
    for d in candidate_dates:
        o=make_outcome(histories,date_maps,d,None)
        if o is not None: outcomes[d]=o
    scales=fit_scales(feat,dates)
    results={}
    for control_name,control_dates in (("shock_only",shock_only),("ordinary_matched",ordinary)):
        pairs=matched_pairs(treatments,control_dates,feat,scales,outcomes,set(),date_index)
        results[control_name]={}
        for p,(start,end) in PERIODS.items():
            pp=[x for x in pairs if period(x["treated_date"])==p]
            results[control_name][p]={"by_cost_bps":{str(c):summarize(pp,c) for c in COSTS},
                "pairs":pp}
    quality={"usable_equities":coverage["instruments"],"panel_dates":len(daily),
        "first_date":min(daily) if daily else None,"last_date":max(daily) if daily else None,
        "shock_compression_events_total":len(events),"eligible_treatment_dates_h5_nonoverlap":len(treatments),
        "shock_only_candidates":len(shock_only),"ordinary_candidates":len(ordinary),
        "outcome_dates":len(outcomes),"matched_feature_names":list(FEATURES),
        "feature_scaling":"training-only median and 1.4826*MAD; fallback training standard deviation",
        "matching":"1:1 nearest-neighbour without replacement, within same train/2025/2026 period; Euclidean distance in robust-standardized features; max distance 3.0"}
    report={"run_date":date.today().isoformat(),"module":"E07 H5 Matched-Control Audit v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,"thresholds":threshold,"quality":quality,
        "treatment_definition":"Frozen E07 dispersion shock followed by compression; bottom-quintile LONG and top-quintile SHORT based on trailing 5-session returns; next available open entry; close after H5.",
        "controls":{"shock_only":"Previous panel date dispersion >= frozen train q80 shock threshold, but current date fails frozen compression condition.",
            "ordinary_matched":"Previous panel date is not a dispersion shock; excludes treated events."},
        "matching_features":{"market_vol20":"standard deviation of previous 20 eligible daily market-proxy median returns",
            "market_return20":"compounded previous 20 eligible daily market-proxy median returns",
            "current_dispersion":"current-date cross-sectional return IQR"},
        "matching_protocol":"1:1 nearest neighbour without replacement within the same chronological split; robust feature scaling fitted on training dates only; no outcomes used for matching; maximum standardized Euclidean distance 3.0.",
        "outcome":"Same H5 50/50 long-bottom/short-top paired spread for treatment and controls; signal after close, next instrument open, exit after 5 instrument sessions.",
        "costs_bps_round_trip_per_leg":list(COSTS),
        "results":results,
        "limitations":["Matching is observational, not causal randomization; unobserved confounders remain.",
            "Small event counts can leave many treatment dates unmatched; report pair counts and do not infer from tiny samples.",
            "Control selection uses market conditions only, not future outcomes; training-only scaling.",
            "Cost assumptions are flat; equal costs cancel in treatment-minus-control difference but net absolute returns still depend on the assumed cost.",
            "Market proxy is median of available equities, not official MOEX index; membership varies; 39-equity universe may have survivorship bias.",
            "Union-calendar sessions and calendar mapping are imperfect; 1,122 unmapped calendar dates in snapshot.",
            "2026 partial is not a blind independent test; no portfolio allocation/CAGR/drawdown model.",
            "No futures, broker access, live orders, capital allocation or position sizing."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"e07_h5_matched_control_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"quality":quality,"results":{k:{p:v["by_cost_bps"]["30"] for p,v in z.items()} for k,z in results.items()}},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",type=Path,default=Path("reports/multi_timeframe_candles"))
    p.add_argument("--calendar",type=Path,default=Path("reports/moex_stock_calendar.json"))
    p.add_argument("--out-dir",type=Path,default=Path("reports/research"))
    a=p.parse_args();run(a.data_dir,a.calendar,a.out_dir)
if __name__=="__main__":main()
