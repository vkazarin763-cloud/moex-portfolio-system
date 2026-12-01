#!/usr/bin/env python3
"""M3.1 filter comparisons, research-only. Same M3 universe and portfolio rules."""
import json, math, sys
from pathlib import Path
from datetime import date
try:
    from m3_portfolio import common_panel, calc_metrics, target_weights, COST_RATE, MAX_WEIGHT
    from m3_portfolio import load_clean_histories
except ImportError:
    from scripts.m3_portfolio import common_panel, calc_metrics, target_weights, COST_RATE, MAX_WEIGHT, load_clean_histories

def run_variant(histories, mode):
    symbols=sorted(histories)
    dates, prices=common_panel(histories)
    indexes={s:{b["date"]:i for i,b in enumerate(histories[s])} for s in symbols}
    returns=[]; turnovers=[]; holdings=[]; previous={}
    equity=1.0; peak=1.0; paused=False
    asset_daily={s:[] for s in symbols}
    for i in range(len(dates)-1):
        day,next_day=dates[i],dates[i+1]
        base=target_weights(symbols,histories,indexes,day)
        # 50-day market regime based on mean trailing returns (not price-level averaging).
        market_trend=[]
        vols=[]
        for s in symbols:
            idx=indexes[s].get(day)
            if idx is None or idx<50: continue
            bars=histories[s]
            market_trend.append(bars[idx]["close"]/bars[idx-50]["close"]-1)
            daily=[bars[k]["close"]/bars[k-1]["close"]-1 for k in range(idx-20+1,idx+1)]
            mean=sum(daily)/len(daily)
            vols.append((s,math.sqrt(sum((x-mean)**2 for x in daily)/len(daily))))
        trend_ok=bool(market_trend) and sum(market_trend)/len(market_trend)>0
        median_vol=sorted(v for _,v in vols)[len(vols)//2] if vols else float("inf")
        target=base
        if mode=="market_trend" and not trend_ok: target={}
        if mode=="volatility" and vols:
            target={s:w for s,w in base.items() if dict(vols).get(s,0)<=median_vol}
        if mode=="drawdown_guard" and paused: target={}
        turnover=sum(abs(target.get(s,0)-previous.get(s,0)) for s in symbols)
        gross=0.0
        for s in symbols:
            r=prices[s][next_day]/prices[s][day]-1
            asset_daily[s].append(r)
            gross+=target.get(s,0)*r
        net=gross-turnover*COST_RATE
        returns.append(net); turnovers.append(turnover); holdings.append(len(target))
        equity*=1+net; peak=max(peak,equity)
        if mode=="drawdown_guard" and equity/peak-1<=-0.10: paused=True
        previous=target
    metrics=calc_metrics(returns,turnovers,holdings)
    metrics["paused_after_10pct_drawdown"]=paused if mode=="drawdown_guard" else None
    return metrics

def main():
    histories,_=load_clean_histories()
    if len(histories)<3: raise RuntimeError("Need >=3 clean instruments for M3.1")
    variants={name:run_variant(histories,mode) for name,mode in [
        ("baseline","baseline"),("market_trend_filter","market_trend"),
        ("volatility_filter","volatility"),("drawdown_guard_10pct","drawdown_guard")]}
    report={"run_date":date.today().isoformat(),"research_only":True,"execution_enabled":False,
        "sample_symbols":sorted(histories),"variants":variants,
        "method_note":"Same M3 clean sample, Donchian20 selection, momentum ranking, max 10 holdings/10% each, common dates, no look-ahead; 10bp turnover cost. Market filter requires mean cross-sectional 50-observation return >0. Volatility filter excludes holdings above median 20-day realized volatility. Drawdown guard stops new holdings permanently after portfolio drawdown reaches 10%. Exploratory, not production-ready."}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m3_1_experiments.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False,indent=2))
    print("M3.1 RESULT: PASS")
if __name__=="__main__":
    try: main()
    except Exception as e:
        print(f"M3.1 FAIL: {type(e).__name__}: {e}",file=sys.stderr)
        raise
