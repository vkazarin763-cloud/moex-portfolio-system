#!/usr/bin/env python3
"""Batch F cross-sectional residual and risk-asymmetry research; read-only."""
from __future__ import annotations
import argparse, json, math, statistics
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

def qtile(xs,q):
    a=sorted(float(x) for x in xs if math.isfinite(float(x)))
    if not a: raise ValueError("empty threshold sample")
    p=(len(a)-1)*q; lo=int(p); hi=math.ceil(p)
    return a[lo] if lo==hi else a[lo]*(hi-p)+a[hi]*(p-lo)

def mean(xs): return statistics.fmean(xs) if xs else None
def median(xs): return statistics.median(xs) if xs else None

def build_panel(histories):
    bydate=defaultdict(dict)
    for sym,rows in histories.items():
        for i in range(1,len(rows)):
            p=float(rows[i-1]["close"]); c=float(rows[i]["close"])
            if p>0 and c>0: bydate[rows[i]["date"]][sym]={"ret":c/p-1,"row":rows[i],"prev":rows[i-1]}
    market={}
    for d,items in bydate.items():
        if len(items)>=10: market[d]=statistics.median(v["ret"] for v in items.values())
    dates=sorted(market)
    return bydate,market,dates

def rolling_beta(sym, rows, idx, market):
    pairs=[]
    for j in range(max(1,idx-60),idx):
        d=rows[j]["date"]
        if d in market:
            p=float(rows[j-1]["close"]); c=float(rows[j]["close"])
            if p>0: pairs.append((c/p-1,market[d]))
    if len(pairs)<40:return None
    xs=[x for x,y in pairs]; ys=[y for x,y in pairs]
    vy=statistics.pvariance(ys)
    if vy<=1e-12:return None
    return sum((x-mean(xs))*(y-mean(ys)) for x,y in pairs)/len(pairs)/vy

def build_features(histories, bydate, market):
    residual={}; beta_map={}; semis={}; efficiency={}; daily_events=[]
    for sym,rows in histories.items():
        rr={}
        for i in range(61,len(rows)):
            d=rows[i]["date"]
            b=rolling_beta(sym,rows,i,market)
            if b is None or d not in market:continue
            r=float(rows[i]["close"])/float(rows[i-1]["close"])-1
            rr[d]=r-b*market[d]; beta_map[(sym,d)]=b
        residual[sym]=rr
        for i in range(21,len(rows)-1):
            d=rows[i]["date"]
            if d not in bydate or sym not in bydate[d]:continue
            rets=[float(rows[j]["close"])/float(rows[j-1]["close"])-1 for j in range(i-19,i+1)]
            down=sum(x*x for x in rets if x<0)/20
            up=sum(x*x for x in rets if x>0)/20
            semis[(sym,d)]=down/(up+1e-12)
            tail=[rows[j]["date"] for j in range(i-9,i+1)]
            vals=[rr[x] for x in tail if x in rr]
            if len(vals)==10:
                denom=sum(abs(x) for x in vals)
                if denom>1e-12: efficiency[(sym,d)]=(abs(sum(vals))/denom,sum(vals))
    return residual,beta_map,semis,efficiency

def make_event(hyp,sym,rows,i,direction,extra=None):
    e={"hypothesis":hyp,"symbol":sym,"i":i,"date":rows[i]["date"],"direction":direction}
    if extra:e.update(extra)
    return e

def generate_events(histories,bydate,market,residual,semis,efficiency,thresholds):
    events=defaultdict(list); corr_series=[]; dispersion={}
    dates=sorted(market)
    # Market cross-sectional correlation and dispersion; same-date constituents, pairwise complete 20-session windows.
    returns_by_symbol={}
    for sym,rows in histories.items():
        returns_by_symbol[sym]={rows[i]["date"]:float(rows[i]["close"])/float(rows[i-1]["close"])-1 for i in range(1,len(rows))}
    for k,d in enumerate(dates):
        if k<20:continue
        window=dates[k-19:k+1]
        syms=[s for s in histories if sum(x in returns_by_symbol[s] for x in window)>=15]
        vals=[]
        for a in range(len(syms)):
            for b in range(a+1,len(syms)):
                common=[x for x in window if x in returns_by_symbol[syms[a]] and x in returns_by_symbol[syms[b]]]
                if len(common)<15:continue
                xa=[returns_by_symbol[syms[a]][x] for x in common]; xb=[returns_by_symbol[syms[b]][x] for x in common]
                ma,mb=mean(xa),mean(xb); va=sum((x-ma)**2 for x in xa); vb=sum((x-mb)**2 for x in xb)
                if va>1e-12 and vb>1e-12:
                    vals.append(sum((x-ma)*(y-mb) for x,y in zip(xa,xb))/math.sqrt(va*vb))
        if len(syms)>=10 and vals:
            corr_series.append((d,mean(vals),len(vals)))
        items=bydate.get(d,{})
        if len(items)>=10:
            total=sum(abs(v["ret"]) for v in items.values())
            dispersion[d]=statistics.pstdev(v["ret"] for v in items.values())
            if total>0:
                concentration=sum(sorted((abs(v["ret"]) for v in items.values()),reverse=True)[:3])/total
                if concentration>=thresholds["f04_concentration_q80"] and abs(market[d])>1e-12:
                    for sym,v in items.items():
                        i=next((j for j,r in enumerate(histories[sym]) if r["date"]==d),None)
                        if i is not None and i+1<len(histories[sym]):
                            events["F04_market_move_concentration"].append({"hypothesis":"F04_market_move_concentration","symbol":sym,"i":i,"date":d,"direction":1 if market[d]>0 else -1,"concentration":concentration,"market_return":market[d]})
    # F01 residual shock and F05 residual efficiency.
    residual_train=[v for mp in residual.values() for d,v in mp.items() if d<=TRAIN_END]
    rlo,rhi=qtile(residual_train,.10),qtile(residual_train,.90)
    for sym,rows in histories.items():
        idx={r["date"]:i for i,r in enumerate(rows)}
        for d,r in residual[sym].items():
            if d in idx and r<=rlo:
                events["F01_residual_shock"].append(make_event("F01_residual_shock",sym,rows,idx[d],1,{"residual":r}))
            elif d in idx and r>=rhi:
                events["F01_residual_shock"].append(make_event("F01_residual_shock",sym,rows,idx[d],-1,{"residual":r}))
        for (s,d),(eff,cum) in efficiency.items():
            if s!=sym:continue
            i=idx[d]
            if eff>=thresholds["f05_efficiency_q80"] and cum<=thresholds["f05_residual_q33"]:
                events["F05_residual_trend_efficiency"].append(make_event("F05_residual_trend_efficiency",sym,rows,i,-1,{"efficiency":eff,"cum_residual":cum}))
            elif eff>=thresholds["f05_efficiency_q80"] and cum>=thresholds["f05_residual_q67"]:
                events["F05_residual_trend_efficiency"].append(make_event("F05_residual_trend_efficiency",sym,rows,i,1,{"efficiency":eff,"cum_residual":cum}))
    # F03 semivariance imbalance with four separately reported directional variants.
    semi_train=[v for (s,d),v in semis.items() if d<=TRAIN_END]
    ret_train=[float(rows[i]["close"])/float(rows[i-1]["close"])-1 for rows in histories.values() for i in range(1,len(rows)) if rows[i]["date"]<=TRAIN_END]
    negshock=qtile(ret_train,.10); posshock=qtile(ret_train,.90)
    for sym,rows in histories.items():
        idx={r["date"]:i for i,r in enumerate(rows)}
        for (s,d),ratio in semis.items():
            if s!=sym or ratio< thresholds["f03_semivar_q80"]:continue
            i=idx[d]; dayret=float(rows[i]["close"])/float(rows[i-1]["close"])-1
            if dayret<=negshock:
                events["F03_downshock_continue"].append(make_event("F03_downshock_continue",sym,rows,i,-1,{"imbalance":ratio}))
                events["F03_downshock_reverse"].append(make_event("F03_downshock_reverse",sym,rows,i,1,{"imbalance":ratio}))
            elif dayret>=posshock:
                events["F03_upshock_continue"].append(make_event("F03_upshock_continue",sym,rows,i,1,{"imbalance":ratio}))
                events["F03_upshock_reverse"].append(make_event("F03_upshock_reverse",sym,rows,i,-1,{"imbalance":ratio}))
    # F02 event study: high rolling correlation and forward change in correlation/dispersion.
    corr_train=[v for d,v,n in corr_series if d<=TRAIN_END]
    if corr_train:
        corr_cut=qtile(corr_train,.80)
        for k,(d,corr,n_pairs) in enumerate(corr_series):
            if corr<corr_cut or k+5>=len(corr_series):continue
            d2,c2,_=corr_series[k+5]
            ds=[x for x in dispersion if d<x<=d2]
            if not ds:continue
            corr_next=c2-corr
            disp_next=dispersion[ds[-1]]-dispersion[d] if d in dispersion else None
            events["F02_correlation_shock"].append({"date":d,"corr":corr,"delta_corr_h5":corr_next,"delta_dispersion_h5":disp_next,"pairs":n_pairs,"end_date":d2})
    return events,{"f01_residual_q10":rlo,"f01_residual_q90":rhi,"f03_shock_q10":negshock,"f03_shock_q90":posshock},corr_series

def trade_stats(trades,cost):
    vals=[x["gross_bps"]-cost for x in trades]
    if not vals:return {"n":0,"mean_net_bps":None,"median_net_bps":None,"win_rate_pct":None,"profit_factor":None}
    wins=[x for x in vals if x>0]; losses=[x for x in vals if x<0]
    return {"n":len(vals),"mean_net_bps":mean(vals),"median_net_bps":median(vals),"win_rate_pct":sum(x>0 for x in vals)/len(vals)*100,
      "profit_factor":sum(wins)/abs(sum(losses)) if losses else None}

def backtest(events,histories,horizon):
    out=[]
    for hyp,items in events.items():
        if hyp=="F02_correlation_shock":continue
        bysym=defaultdict(list)
        for e in items:
            if "symbol" in e:bysym[e["symbol"]].append(e)
        for sym,evs in bysym.items():
            rows=histories[sym]; next_free=0
            for e in sorted(evs,key=lambda x:x["i"]):
                i=e["i"]; ent=i+1; ex=i+horizon
                if i<next_free or ex>=len(rows):continue
                entry=float(rows[ent]["open"]); exitp=float(rows[ex]["close"])
                if entry<=0:continue
                out.append({"hypothesis":hyp,"symbol":sym,"signal_date":e["date"],"exit_date":rows[ex]["date"],
                    "gross_bps":(exitp/entry-1)*e["direction"]*10000,"direction":e["direction"]})
                next_free=ex+1
    return out

def period_trades(trades,start,end):
    return [t for t in trades if t["signal_date"]>=start and (end is None or t["exit_date"]<=end)]

def summarise(trades):
    bysym=defaultdict(list)
    for t in trades:bysym[t["symbol"]].append(t)
    eligible=[trade_stats(v,30) for v in bysym.values() if len(v)>=3]
    pos=[max(t["gross_bps"]-30,0) for t in trades]
    return {"costs":{str(c):trade_stats(trades,c) for c in COSTS},
      "symbol_breadth_min_3_trades":{"eligible":len(eligible),"positive":sum(x["mean_net_bps"]>0 for x in eligible)},
      "top5_positive_net_share_pct":sum(sorted(pos,reverse=True)[:5])/sum(pos)*100 if sum(pos)>0 else None}

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage.update({"calendar_coverage_complete":bool(cal.get("coverage_complete",False)),"unmapped_calendar_dates":cal.get("unmapped_calendar_dates",0)})
    bydate,market,dates=build_panel(histories)
    residual,beta_map,semis,efficiency=build_features(histories,bydate,market)
    # Fit all selection thresholds on train observations only.
    comp=[]
    for sym,rows in histories.items():
        rr=residual[sym]
        for (s,d),(eff,cum) in efficiency.items():
            if s==sym and d<=TRAIN_END:comp.append(eff)
    semi_train=[v for (s,d),v in semis.items() if d<=TRAIN_END]
    f04_train=[]
    for d,items in bydate.items():
        if d<=TRAIN_END and len(items)>=10:
            total=sum(abs(v["ret"]) for v in items.values())
            if total:f04_train.append(sum(sorted((abs(v["ret"]) for v in items.values()),reverse=True)[:3])/total)
    residual_train=[v for mp in residual.values() for d,v in mp.items() if d<=TRAIN_END]
    cum_train=[cum for (s,d),(eff,cum) in efficiency.items() if d<=TRAIN_END]
    thresholds={"f03_semivar_q80":qtile(semi_train,.80),"f04_concentration_q80":qtile(f04_train,.80),
      "f05_efficiency_q80":qtile(comp,.80),"f05_residual_q33":qtile(cum_train,1/3),"f05_residual_q67":qtile(cum_train,2/3)}
    events,extra,corr_series=generate_events(histories,bydate,market,residual,semis,efficiency,thresholds)
    thresholds.update(extra)
    report={"run_date":date.today().isoformat(),"module":"Batch F cross-sectional residual and risk asymmetry v1",
      "data_source":"existing persisted daily OHLCV snapshot; no candle download","universe":coverage,
      "market_proxy":"median of daily returns from >=10 available equities; not official MOEX index",
      "thresholds_train_only":thresholds,"protocol":{"signal":"at close; enter next available open; exit close after H instrument sessions",
        "horizons":list(HORIZONS),"costs_round_trip_bps":list(COSTS),"non_overlap":"one active trade per symbol and hypothesis/horizon",
        "period_purging":"trade exit must remain within period"},
      "hypotheses":{},"results":[],"event_studies":{},"limitations":[
       "2025 and partial 2026 have been inspected in prior research; 2026 is not a blind holdout.",
       "Beta/residual estimation is rolling and past-only; 60 paired sessions, minimum 40.",
       "F02 is a diagnostic event study, not a trading strategy; correlation uses pairwise-complete returns.",
       "39-stock universe may have survivorship bias; 1,122 calendar dates unmapped; futures excluded.",
       "Flat costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact not fully modelled.",
       "No portfolio allocation or concurrent capital model; event expectancy is not portfolio CAGR.",
       "No matched-control causal claim; exploratory first screen only. Research only; no broker or live orders."]}
    descriptions={"F01_residual_shock":"Stock-specific residual return outside pooled training q10/q90; fade residual next session.",
      "F02_correlation_shock":"Rolling 20-session average pairwise correlation above training q80; report H5 correlation and dispersion changes, no P&L.",
      "F03_downshock_continue":"Semivariance imbalance above train q80 and daily return below train q10; SHORT.",
      "F03_downshock_reverse":"Same event; LONG.",
      "F03_upshock_continue":"Semivariance imbalance above train q80 and daily return above train q90; LONG.",
      "F03_upshock_reverse":"Same event; SHORT.",
      "F04_market_move_concentration":"Top-three absolute returns' share above train q80; test market-proxy direction continuation and reversal.",
      "F05_residual_trend_efficiency":"10-session residual efficiency above train q80 and cumulative residual return outside train q33/q67; continuation."}
    report["hypotheses"]=descriptions
    # F02 event study stats and unconditional reference.
    f02=events.get("F02_correlation_shock",[])
    report["event_studies"]["F02"]={}
    for pname,(pstart,pend) in SPLITS.items():
        selected=[x for x in f02 if x["date"]>=pstart and (pend is None or x["end_date"]<=pend)]
        controls=[corr_series[j+5][1]-corr_series[j][1] for j in range(max(0,len(corr_series)-5))
                  if corr_series[j][0]>=pstart and (pend is None or corr_series[j+5][0]<=pend)]
        report["event_studies"]["F02"][pname]={"n":len(selected),
          "mean_delta_corr_h5":mean([x["delta_corr_h5"] for x in selected]),
          "median_delta_corr_h5":median([x["delta_corr_h5"] for x in selected]),
          "mean_delta_dispersion_h5":mean([x["delta_dispersion_h5"] for x in selected if x["delta_dispersion_h5"] is not None]),
          "median_delta_dispersion_h5":median([x["delta_dispersion_h5"] for x in selected if x["delta_dispersion_h5"] is not None]),
          "unconditional_mean_delta_corr_h5":mean(controls),
          "unconditional_median_delta_corr_h5":median(controls)}
    for h in HORIZONS:
        trades=backtest(events,histories,h)
        for hyp in sorted(set(t["hypothesis"] for t in trades)):
            ts=[t for t in trades if t["hypothesis"]==hyp]
            report["results"].append({"horizon":h,"hypothesis":hyp,"periods":{
              name:summarise(period_trades(ts,start,end)) for name,(start,end) in SPLITS.items()}})
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"batch_f_audit_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"universe":coverage["instruments"],"thresholds":thresholds,
      "results":[{"h":x["horizon"],"hypothesis":x["hypothesis"],"validation":x["periods"]["validation_2025"]["costs"]["30"],"test":x["periods"]["test_2026_partial"]["costs"]["30"]} for x in report["results"]],
      "F02":report["event_studies"]["F02"]},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports")
    a=p.parse_args();run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__":main()
