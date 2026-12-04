#!/usr/bin/env python3
"""Batch H stock/market interaction hypotheses; deterministic research-only screen."""
from __future__ import annotations
import argparse,json,math,statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
try:
    from scripts.price_prediction_engine import load_data
except ModuleNotFoundError:
    from price_prediction_engine import load_data

HORIZONS=(1,3,5,10)
COSTS=(10,20,30)
TRAIN_END="2024-12-31"
SPLITS={"train":("0000-01-01","2024-12-31"),"validation_2025":("2025-01-01","2025-12-31"),"test_2026_partial":("2026-01-01",None)}
MIN_NAMES=10
BETA_WINDOW=60
MIN_BETA=40

def qtile(xs,q):
    a=sorted(float(x) for x in xs if math.isfinite(float(x)))
    if not a: raise ValueError("empty train threshold sample")
    p=(len(a)-1)*q; lo=int(p); hi=math.ceil(p)
    return a[lo] if lo==hi else a[lo]*(hi-p)+a[hi]*(p-lo)
def avg(xs): return statistics.fmean(xs) if xs else None
def med(xs): return statistics.median(xs) if xs else None
def period(d):
    for name,(a,b) in SPLITS.items():
        if d>=a and (b is None or d<=b): return name
    return None

def build_panel(histories):
    returns=defaultdict(dict); indices={}
    for sym,rows in histories.items():
        indices[sym]={r["date"]:i for i,r in enumerate(rows)}
        for i in range(1,len(rows)):
            p=float(rows[i-1]["close"]); c=float(rows[i]["close"])
            if p>0 and c>0 and math.isfinite(p) and math.isfinite(c):
                returns[rows[i]["date"]][sym]=c/p-1
    dates=sorted(d for d,x in returns.items() if len(x)>=MIN_NAMES)
    proxy={}; breadth={}; dispersion={}; counts={}
    for d in dates:
        xs=list(returns[d].values())
        proxy[d]=statistics.median(xs)
        breadth[d]=sum(x>0 for x in xs)/len(xs)
        dispersion[d]=statistics.pstdev(xs)
        counts[d]=len(xs)
    aligned={}
    for sym in histories:
        aligned[sym]={d:returns[d][sym] for d in dates if sym in returns[d]}
    return dates,returns,aligned,indices,proxy,breadth,dispersion,counts

def rolling_beta(sym,d,prior_dates,aligned,proxy):
    eligible=[x for x in prior_dates if x in aligned[sym] and x in proxy]
    eligible=eligible[-BETA_WINDOW:]
    if len(eligible)<MIN_BETA:return None
    xs=[aligned[sym][x] for x in eligible]; ys=[proxy[x] for x in eligible]
    vy=statistics.pvariance(ys)
    if vy<=1e-12:return None
    mx,my=avg(xs),avg(ys)
    return avg([(x-mx)*(y-my) for x,y in zip(xs,ys)])/vy

def build_features(histories):
    dates,returns,aligned,indices,proxy,breadth,dispersion,counts=build_panel(histories)
    features={}
    for k,d in enumerate(dates):
        if k<20: continue
        prior=dates[:k]
        trend=math.prod(1+proxy[x] for x in dates[k-20:k])-1
        vol=statistics.pstdev(proxy[x] for x in dates[k-20:k])
        for sym,r in returns[d].items():
            beta=rolling_beta(sym,d,prior,aligned,proxy)
            residual=r-beta*proxy[d] if beta is not None else None
            features[(sym,d)]={"return":r,"beta":beta,"residual":residual,
              "market_return":proxy[d],"breadth":breadth[d],"dispersion":dispersion[d],
              "market_trend_20_prior":trend,"market_vol_20_prior":vol,"n_names":counts[d]}
    return dates,indices,features,proxy,breadth,dispersion,counts

def fit_thresholds(features):
    train=[v for (s,d),v in features.items() if d<=TRAIN_END]
    mr=[abs(v["market_return"]) for v in train]
    br=[v["breadth"] for v in train]
    ds=[v["dispersion"] for v in train]
    residual=[v["residual"] for v in train if v["residual"] is not None]
    beta=[v["beta"] for v in train if v["beta"] is not None]
    if min(len(mr),len(br),len(ds),len(residual),len(beta))<100:
        raise ValueError("Insufficient training observations for frozen thresholds")
    return {"market_abs_return_q67":qtile(mr,2/3),
      "breadth_q20":qtile(br,.20),"breadth_q80":qtile(br,.80),
      "dispersion_q80":qtile(ds,.80),"residual_q10":qtile(residual,.10),
      "residual_q90":qtile(residual,.90),"beta_q80":qtile(beta,.80),
      "train_feature_rows":len(train),"train_residual_rows":len(residual),
      "train_beta_rows":len(beta)}

def generate_events(histories,indices,features,t):
    events=defaultdict(list)
    bydate=defaultdict(list)
    for (sym,d),f in features.items(): bydate[d].append((sym,f))
    for d,items in bydate.items():
        m=items[0][1]["market_return"]; b=items[0][1]["breadth"]
        abs_cut=t["market_abs_return_q67"]
        if m>=abs_cut and b>=t["breadth_q80"]:
            for sym,f in items: events["H01_breadth_confirmed_thrust"].append((sym,d,1))
        elif m<=-abs_cut and b<=t["breadth_q20"]:
            for sym,f in items: events["H01_breadth_confirmed_thrust"].append((sym,d,-1))
        prior_trend=items[0][1]["market_trend_20_prior"]
        if prior_trend>0 and b<=t["breadth_q20"]:
            for sym,f in items: events["H03_breadth_price_disagreement"].append((sym,d,-1))
        elif prior_trend<0 and b>=t["breadth_q80"]:
            for sym,f in items: events["H03_breadth_price_disagreement"].append((sym,d,1))
        if items[0][1]["dispersion"]>=t["dispersion_q80"] and abs(m)>1e-12:
            direction=1 if m>0 else -1
            for sym,f in items: events["H04_dispersion_shock_direction"].append((sym,d,direction))
        for sym,f in items:
            r=f["residual"]
            if r is not None:
                if m>0 and r<=t["residual_q10"]:
                    events["H02_stock_market_divergence"].append((sym,d,1))
                elif m<0 and r>=t["residual_q90"]:
                    events["H02_stock_market_divergence"].append((sym,d,-1))
            beta=f["beta"]; trend=f["market_trend_20_prior"]
            if beta is not None and beta>=t["beta_q80"]:
                if trend>0: events["H05_high_beta_trend_participation"].append((sym,d,1))
                elif trend<0: events["H05_high_beta_trend_participation"].append((sym,d,-1))
    return events

def backtest(events,histories,indices,h):
    out=[]
    for hyp,items in events.items():
        bysym=defaultdict(list)
        for sym,d,direction in items:bysym[sym].append((d,direction))
        for sym,signals in bysym.items():
            rows=histories[sym]; next_free=-1
            for d,direction in sorted(signals):
                i=indices[sym].get(d)
                if i is None or i<next_free:continue
                entry_i=i+1; exit_i=i+h
                if exit_i>=len(rows):continue
                entry=float(rows[entry_i]["open"]); exitp=float(rows[exit_i]["close"])
                if not (entry>0 and exitp>0):continue
                exit_date=rows[exit_i]["date"]
                if period(d)!=period(exit_date):continue
                out.append({"hypothesis":hyp,"symbol":sym,"signal_date":d,"exit_date":exit_date,
                  "direction":direction,"gross_bps":(exitp/entry-1)*direction*10000})
                next_free=exit_i+1
    return out

def stats(trades,cost):
    vals=[x["gross_bps"]-cost for x in trades]
    if not vals:return {"n":0,"mean_net_bps":None,"median_net_bps":None,"win_rate_pct":None,"profit_factor":None,
      "breadth_min3":{"eligible":0,"positive":0},"top5_positive_share_pct":None}
    wins=[x for x in vals if x>0]; losses=[x for x in vals if x<0]
    by=defaultdict(list)
    for t,v in zip(trades,vals):by[t["symbol"]].append(v)
    eligible=[v for v in by.values() if len(v)>=3]
    positive=sum(v for v in vals if v>0)
    top5=sum(sorted((v for v in vals if v>0),reverse=True)[:5])
    return {"n":len(vals),"mean_net_bps":avg(vals),"median_net_bps":med(vals),
      "win_rate_pct":100*sum(v>0 for v in vals)/len(vals),
      "profit_factor":sum(wins)/abs(sum(losses)) if losses else None,
      "breadth_min3":{"eligible":len(eligible),"positive":sum(avg(v)>0 for v in eligible)},
      "top5_positive_share_pct":100*top5/positive if positive>0 else None}

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage.update({"calendar_coverage_complete":bool(cal.get("coverage_complete",False)),
      "unmapped_calendar_dates":cal.get("unmapped_calendar_dates",0)})
    dates,indices,features,proxy,breadth,dispersion,counts=build_features(histories)
    thresholds=fit_thresholds(features); events=generate_events(histories,indices,features,thresholds)
    results={}
    for h in HORIZONS:
        trades=backtest(events,histories,indices,h)
        for pname,(start,end) in SPLITS.items():
            selected=[x for x in trades if x["signal_date"]>=start and (end is None or x["exit_date"]<=end)]
            results.setdefault(pname,{})[str(h)]={}
            for hyp in events:
                cell=[x for x in selected if x["hypothesis"]==hyp]
                results[pname][str(h)][hyp]={str(c):stats(cell,c) for c in COSTS}
    last=max(r["date"] for rows in histories.values() for r in rows)
    report={"run_date":date.today().isoformat(),"module":"Batch H stock-market interaction first screen",
      "research_only":True,"live_trading":False,"broker_access":False,
      "data_source":"persisted daily OHLCV snapshot; no candle download","universe":coverage,
      "last_candle_date":last,"market_proxy":{"definition":"cross-sectional median of same-day available stock returns; not official MOEX index",
        "minimum_names_per_date":MIN_NAMES,"eligible_dates":len(dates)},
      "feature_timing":"beta and market 20-session features use only observations strictly before the signal date; same-day breadth, dispersion and market return are known at close; entry next available open.",
      "thresholds_train_only":thresholds,"event_counts":{k:len(v) for k,v in events.items()},
      "horizons_sessions":list(HORIZONS),"costs_round_trip_bps":list(COSTS),"results":results,
      "limitations":["2025 and partial 2026 have been inspected in prior research; neither is a blind holdout.",
        "Internal median-return proxy is not the official MOEX index and constituent coverage changes by date.",
        "This first screen has no matched controls; positive event returns do not establish incremental edge.",
        "Flat costs are assumptions; spread, slippage, short borrow, financing, dividends, corporate actions, taxes and market impact are not fully modelled.",
        "Potential survivorship bias; calendar coverage incomplete; futures excluded.",
        "Trade-level expectancy is not portfolio CAGR; no allocation or concurrency model."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"batch_h_audit_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    lines=["# Batch H — Stock/Market Interaction Audit","",f"Last candle: {last}  ",f"Eligible market dates: {len(dates)}  ",
      f"Train-frozen thresholds: {json.dumps(thresholds,ensure_ascii=False)}","","Mean net bps (n) at 30 bps round-trip costs.",""]
    for pname in SPLITS:
        lines += [f"## {pname}",""]
        for h in HORIZONS:
            lines += [f"### H{h}","| Hypothesis | Mean net bps (n) | Median | Win % | PF | Breadth + / eligible | Top-5 share |","|---|---:|---:|---:|---:|---:|---:|"]
            for hyp in events:
                s=results[pname][str(h)][hyp]["30"]; fmt=lambda x:"n/a" if x is None else f"{x:.1f}"
                b=s["breadth_min3"]
                lines.append(f"| {hyp} | {fmt(s['mean_net_bps'])} ({s['n']}) | {fmt(s['median_net_bps'])} | {fmt(s['win_rate_pct'])} | {fmt(s['profit_factor'])} | {b['positive']}/{b['eligible']} | {fmt(s['top5_positive_share_pct'])}% |")
            lines.append("")
    lines += ["## Cost stress — mean net bps","","| Period | Horizon | Hypothesis | 10 bps | 20 bps | 30 bps |","|---|---:|---|---:|---:|---:|"]
    for pname in SPLITS:
        for h in HORIZONS:
            for hyp in events:
                vals=[results[pname][str(h)][hyp][str(c)]["mean_net_bps"] for c in COSTS]
                lines.append(f"| {pname} | H{h} | {hyp} | "+" | ".join("n/a" if x is None else f"{x:.1f}" for x in vals)+" |")
    lines += ["","## Limitations",""]+["- "+x for x in report["limitations"]]
    (out_dir/"BATCH_H_AUDIT_BASELINE.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"thresholds":thresholds,"event_counts":report["event_counts"],"last_candle_date":last},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports/research")
    a=p.parse_args()
    run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__":main()
