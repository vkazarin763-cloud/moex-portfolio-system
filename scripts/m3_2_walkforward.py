#!/usr/bin/env python3
"""M3.2 walk-forward validation of the market regime filter. Research only."""
import json, sys
from pathlib import Path
from datetime import date
from m3_portfolio import common_panel, calc_metrics, target_weights, COST_RATE, load_clean_histories

def evaluate(histories, start_i, end_i, lookback=0):
    symbols=sorted(histories)
    dates, prices=common_panel(histories)
    indexes={s:{b["date"]:i for i,b in enumerate(histories[s])} for s in symbols}
    returns=[]; turnovers=[]; holdings=[]; previous={}
    for i in range(start_i, min(end_i, len(dates)-1)):
        day,next_day=dates[i],dates[i+1]
        target=target_weights(symbols,histories,indexes,day)
        if lookback:
            trailing=[]
            for s in symbols:
                idx=indexes[s].get(day)
                if idx is not None and idx>=lookback:
                    bars=histories[s]
                    trailing.append(bars[idx]["close"]/bars[idx-lookback]["close"]-1)
            if not trailing or sum(trailing)/len(trailing)<=0:
                target={}
        turnover=sum(abs(target.get(s,0)-previous.get(s,0)) for s in symbols)
        gross=sum(target.get(s,0)*(prices[s][next_day]/prices[s][day]-1) for s in symbols)
        returns.append(gross-turnover*COST_RATE)
        turnovers.append(turnover); holdings.append(len(target)); previous=target
    metrics=calc_metrics(returns,turnovers,holdings)
    metrics["market_filter_lookback"]=lookback or None
    return metrics,returns,turnovers,holdings

def main():
    histories,quality=load_clean_histories()
    if len(histories)<3: raise RuntimeError("Need >=3 quality-approved histories")
    dates,_=common_panel(histories); n=len(dates)
    if n<300: raise RuntimeError(f"Need >=300 common dates for 3 walk-forward windows; got {n}")
    windows=[]; combined={k:[[],[],[]] for k in ("baseline","market_filter_50","market_filter_100")}
    variants=[("baseline",0),("market_filter_50",50),("market_filter_100",100)]
    for k in range(3):
        start=(n*k)//3; end=(n*(k+1))//3
        row={"window":k+1,"start":dates[start],"end":dates[end-1],"variants":{}}
        for label,lookback in variants:
            m,rs,ts,hs=evaluate(histories,start,end,lookback)
            row["variants"][label]=m
            combined[label][0].extend(rs); combined[label][1].extend(ts); combined[label][2].extend(hs)
        windows.append(row)
    aggregate={label:calc_metrics(*values) for label,values in combined.items()}
    report={"run_date":date.today().isoformat(),"research_only":True,"execution_enabled":False,
      "source":"public MOEX ISS daily candles","sample_symbols":sorted(histories),
      "calendar":{"start":dates[0],"end":dates[-1],"common_dates":n},
      "method":{"design":"Three chronological, non-overlapping out-of-sample windows. Each window starts flat; signals use only prices available through the prior close. Full pre-window history is retained for indicator warm-up.",
        "variants":{"baseline":"M3 Donchian20 + 20-observation momentum, no regime filter","market_filter_50":"Mean cross-sectional trailing 50-observation return must be >0","market_filter_100":"Mean cross-sectional trailing 100-observation return must be >0"},
        "costs":"Same 5 bps fee + 5 bps slippage per absolute weight turnover as M3",
        "limitations":["Current 31-instrument quality-approved sample only.","Raw prices; corporate actions and dividends are not verified.","No market impact, taxes, financing, borrow, or cash yield modeled.","Three windows are limited historical evidence, not proof of future performance."]},
      "aggregate_oos":aggregate,"windows":windows}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m3_2_walkforward.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False,indent=2)); print("M3.2 RESULT: PASS")
if __name__=="__main__":
    try: main()
    except Exception as exc:
        print(f"M3.2 FAIL: {type(exc).__name__}: {exc}",file=sys.stderr); raise
