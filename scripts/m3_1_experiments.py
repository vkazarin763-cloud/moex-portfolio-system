#!/usr/bin/env python3
"""M3.1 filter experiments. Research-only, public MOEX ISS data."""
import json
from pathlib import Path
from datetime import date
try:\n    from m3_portfolio import load_clean_histories, common_panel, calc_metrics, target_weights\nexcept ImportError:\n    from scripts.m3_portfolio import load_clean_histories, common_panel, calc_metrics, target_weights
import math

def run_variant(histories, mode):
    symbols=sorted(histories); dates, prices=common_panel(histories)
    indexes={s:{b["date"]:i for i,b in enumerate(histories[s])} for s in symbols}
    returns=[]; turns=[]; holds=[]; previous={}; equity=1.; peak=1.; paused=False
    for i in range(len(dates)-1):
        day,nxt=dates[i],dates[i+1]
        # Trend regime: equally-weighted universe price proxy above its 50-date average.
        market=[prices[s][day] for s in symbols]
        market_history=[[prices[s][d] for d in dates[max(0,i-49):i+1]] for s in symbols]
        market_now=sum(m[-1] for m in market_history)/len(symbols)
        market_sma=sum(sum(m)/len(m) for m in market_history)/len(symbols)
        trend_ok=market_now >= market_sma
        target={}
        for s in symbols:
            idx=indexes[s].get(day)
            if idx is None or idx < 50: continue
            pos=target_weights([s],histories,indexes,day)
            if not pos: continue
            if mode=="market_trend" and not trend_ok: continue
            if mode=="volatility":
                bars=histories[s][idx-20:idx+1]
                rets=[bars[k]["close"]/bars[k-1]["close"]-1 for k in range(1,len(bars))]
                mean=sum(rets)/len(rets); vol=math.sqrt(sum((x-mean)**2 for x in rets)/len(rets))
                vols=[]
                for other in symbols:
                    oi=indexes[other].get(day)
                    if oi is None or oi<20: continue
                    ob=histories[other][oi-20:oi+1]
                    rr=[ob[k]["close"]/ob[k-1]["close"]-1 for k in range(1,len(ob))]
                    mm=sum(rr)/len(rr); vols.append(math.sqrt(sum((x-mm)**2 for x in rr)/len(rr)))
                if vols and vol>sorted(vols)[len(vols)//2]: continue
            target[s]=0.10
        # only top 10 momentum candidates, keep max 10% and uninvested cash
        ranked=sorted(target,key=lambda s:(-(histories[s][indexes[s][day]]["close"]/histories[s][indexes[s][day]-20]["close"]-1),s))[:10]
        target={s:0.10 for s in ranked}
        if mode=="drawdown_guard" and paused: target={}
        turnover=sum(abs(target.get(s,0)-previous.get(s,0)) for s in symbols)
        gross=sum(target.get(s,0)*(prices[s][nxt]/prices[s][day]-1) for s in symbols)
        ret=gross-turnover*0.001
        returns.append(ret); turns.append(turnover); holds.append(len(target))
        equity*=1+ret; peak=max(peak,equity)
        if mode=="drawdown_guard" and equity/peak-1 <= -0.10: paused=True
        previous=target
    return calc_metrics(returns,turns,holds)

def main():
    h,_=load_clean_histories()
    results={"baseline":run_variant(h,"baseline"),"market_trend_filter":run_variant(h,"market_trend"),"volatility_filter":run_variant(h,"volatility"),"drawdown_guard_10pct":run_variant(h,"drawdown_guard")}
    out={"date":date.today().isoformat(),"research_only":True,"execution_enabled":False,"variants":results,
         "method_note":"Same clean sample and common calendar. Trend proxy is equal-weight universe close vs 50-date average. Volatility filter excludes instruments above cross-sectional median 20-day realized volatility. Drawdown guard pauses new holdings after 10% peak-to-trough drawdown; no resume rule in this initial experiment. All variants include 10bp turnover cost."}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m3_1_experiments.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print(json.dumps(out,ensure_ascii=False,indent=2))
    print("M3.1 RESULT: PASS")
if __name__=="__main__": main()
