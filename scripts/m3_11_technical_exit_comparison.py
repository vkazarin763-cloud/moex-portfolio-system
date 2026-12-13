#!/usr/bin/env python3
"""M3.11: compare technical-analysis exits on identical Donchian20 entries.

Research only. Exit signals use completed daily bar t and fill at open[t+1].
Every variant has the same initial 1.5x ATR(14) protective stop.
"""
from __future__ import annotations
import csv, json
from datetime import date
from pathlib import Path
from typing import Any

from m3_10_trade_exit_comparison import (
    ATR_PERIOD, COST_BPS_PER_SIDE, STOP_ATR, load_clean_histories,
    apply_ruble_risk_budget, summarize, summarize_by_side,
)
from trade_risk import calculate_atr, TradePlan

VARIANTS = ("atr_stop_signal_only", "ema20_50", "macd", "adx_di",
            "donchian_opposite", "parabolic_sar", "rsi_momentum")


def ema(values: list[float], period: int) -> list[float]:
    out = [float("nan")] * len(values)
    if len(values) < period:
        return out
    alpha = 2.0 / (period + 1)
    value = sum(values[:period]) / period
    out[period - 1] = value
    for i in range(period, len(values)):
        value = alpha * values[i] + (1 - alpha) * value
        out[i] = value
    return out


def indicators(bars: list[dict[str, Any]]) -> dict[str, list[float]]:
    close = [float(b["close"]) for b in bars]
    high = [float(b["high"]) for b in bars]
    low = [float(b["low"]) for b in bars]
    e12, e26 = ema(close, 12), ema(close, 26)
    macd_line = [a-b if a == a and b == b else float("nan") for a,b in zip(e12,e26)]
    signal = ema([0.0 if x != x else x for x in macd_line], 9)
    # Wilder-style directional movement and ADX.
    tr, plus_dm, minus_dm = [], [], []
    for i in range(len(bars)):
        if i == 0:
            tr.append(high[i]-low[i]); plus_dm.append(0.0); minus_dm.append(0.0)
        else:
            up, down = high[i]-high[i-1], low[i-1]-low[i]
            tr.append(max(high[i]-low[i], abs(high[i]-close[i-1]), abs(low[i]-close[i-1])))
            plus_dm.append(up if up > down and up > 0 else 0.0)
            minus_dm.append(down if down > up and down > 0 else 0.0)
    def wilder(values, n=14):
        out=[float("nan")]*len(values)
        if len(values)<=n: return out
        cur=sum(values[1:n+1])/n; out[n]=cur
        for k in range(n+1,len(values)):
            cur=(cur*(n-1)+values[k])/n; out[k]=cur
        return out
    atr=wilder(tr)
    p=wilder(plus_dm); m=wilder(minus_dm)
    pdi=[100*x/y if y and x==x and y==y else float("nan") for x,y in zip(p,atr)]
    mdi=[100*x/y if y and x==x and y==y else float("nan") for x,y in zip(m,atr)]
    dx=[100*abs(x-y)/(x+y) if x==x and y==y and x+y else float("nan") for x,y in zip(pdi,mdi)]
    adx=wilder([0.0 if x!=x else x for x in dx])
    # RSI(14), simple rolling gains/losses (transparent, deterministic).
    rsi=[float("nan")]*len(close)
    for i in range(14,len(close)):
        changes=[close[j]-close[j-1] for j in range(i-13,i+1)]
        gains=sum(max(x,0) for x in changes)/14
        losses=sum(max(-x,0) for x in changes)/14
        rsi[i]=100.0 if losses==0 else 100-100/(1+gains/losses)
    # Parabolic SAR (standard acceleration 0.02, cap 0.20).
    sar=[float("nan")]*len(close)
    if len(close)>2:
        bull=close[1]>=close[0]; ep=high[0] if bull else low[0]
        cur=low[0] if bull else high[0]; af=0.02
        for i in range(1,len(close)):
            candidate=cur+af*(ep-cur)
            if bull:
                candidate=min(candidate,low[i-1],low[i-2] if i>=2 else low[i-1])
                if low[i]<candidate:
                    bull=False; cur=ep; ep=low[i]; af=0.02
                else:
                    cur=candidate
                    if high[i]>ep: ep=high[i]; af=min(.20,af+.02)
            else:
                candidate=max(candidate,high[i-1],high[i-2] if i>=2 else high[i-1])
                if high[i]>candidate:
                    bull=True; cur=ep; ep=high[i]; af=0.02
                else:
                    cur=candidate
                    if low[i]<ep: ep=low[i]; af=min(.20,af+.02)
            sar[i]=cur
    upper=[float("nan")]*len(close); lower=[float("nan")]*len(close)
    for i in range(20,len(close)):
        upper[i]=max(high[i-20:i]); lower[i]=min(low[i-20:i])
    return {"ema20":ema(close,20),"ema50":ema(close,50),
            "macd":macd_line,"macd_signal":signal,"adx":adx,
            "plus_di":pdi,"minus_di":mdi,"rsi":rsi,"sar":sar,
            "donchian_upper":upper,"donchian_lower":lower}


def technical_exit(name: str, i: int, side: str, ind: dict[str,list[float]], bars) -> bool:
    def valid(*xs): return all(x == x for x in xs)
    if name=="ema20_50":
        a,b=ind["ema20"][i],ind["ema50"][i]
        return valid(a,b) and (a<b if side=="LONG" else a>b)
    if name=="macd":
        a,b=ind["macd"][i],ind["macd_signal"][i]
        return valid(a,b) and (a<b if side=="LONG" else a>b)
    if name=="adx_di":
        a,b,d=ind["plus_di"][i],ind["minus_di"][i],ind["adx"][i]
        return valid(a,b,d) and d>=18 and (a<b if side=="LONG" else a>b)
    if name=="donchian_opposite":
        lo,hi=float(bars[i]["low"]),float(bars[i]["high"])
        return lo < ind["donchian_lower"][i] if side=="LONG" else hi > ind["donchian_upper"][i]
    if name=="parabolic_sar":
        s=float(ind["sar"][i]); c=float(bars[i]["close"])
        return valid(s) and (s>c if side=="LONG" else s<c)
    if name=="rsi_momentum":
        r=ind["rsi"][i]
        return valid(r) and (r<50 if side=="LONG" else r>50)
    raise ValueError(name)


def simulate(bars, signals, start, end, variant):
    ind=indicators(bars); trades=[]; pos=None
    for i in range(max(start,ATR_PERIOD+1),min(end-1,len(bars)-1)):
        nxt=bars[i+1]; desired=int(signals[i])
        if pos:
            tech_exit = variant != "atr_stop_signal_only" and technical_exit(variant,i,pos["side"],ind,bars)
            if desired != pos["direction"] or tech_exit:
                reason="SIGNAL_EXIT" if desired != pos["direction"] else "TECHNICAL_EXIT"
                px=float(nxt["open"])
                gross=px-pos["entry"] if pos["side"]=="LONG" else pos["entry"]-px
                cost=(pos["entry"]+px)*COST_BPS_PER_SIDE/10000
                net=gross-cost
                trades.append({"side":pos["side"],"entry":pos["entry"],"exit":px,
                    "exit_reason":reason,"entry_date":pos["entry_date"],"exit_date":nxt["date"],
                    "gross_pnl_per_unit":gross,"net_pnl_per_unit":net,
                    "net_return_pct":net/pos["entry"]*100,"risk_per_unit":pos["risk"],
                    "planned_reward_per_unit":None,"planned_rr":None,
                    "realized_r":net/pos["risk"],"stop_price":pos["stop"],"target_price":None})
                pos=None
            else:
                bar=nxt; stop=pos["stop"]
                hit=(float(bar["low"])<=stop if pos["side"]=="LONG" else float(bar["high"])>=stop)
                if hit:
                    px=min(float(bar["open"]),stop) if pos["side"]=="LONG" else max(float(bar["open"]),stop)
                    gross=px-pos["entry"] if pos["side"]=="LONG" else pos["entry"]-px
                    net=gross-(pos["entry"]+px)*COST_BPS_PER_SIDE/10000
                    trades.append({"side":pos["side"],"entry":pos["entry"],"exit":px,
                        "exit_reason":"STOP_LOSS","entry_date":pos["entry_date"],"exit_date":bar["date"],
                        "gross_pnl_per_unit":gross,"net_pnl_per_unit":net,
                        "net_return_pct":net/pos["entry"]*100,"risk_per_unit":pos["risk"],
                        "planned_reward_per_unit":None,"planned_rr":None,
                        "realized_r":net/pos["risk"],"stop_price":stop,"target_price":None})
                    pos=None
        fresh=desired!=0 and (i==start or int(signals[i-1])!=desired)
        if pos is None and fresh:
            entry=float(nxt["open"]); atr=calculate_atr(bars[:i+1],ATR_PERIOD)
            risk=STOP_ATR*atr; side="LONG" if desired>0 else "SHORT"
            stop=entry-risk if side=="LONG" else entry+risk
            if stop<=0: continue
            # Do not enter if the entry day's range already crossed the protective stop.
            if (side=="LONG" and float(nxt["low"])<=stop) or (side=="SHORT" and float(nxt["high"])>=stop):
                px=min(float(nxt["open"]),stop) if side=="LONG" else max(float(nxt["open"]),stop)
                gross=px-entry if side=="LONG" else entry-px
                net=gross-(entry+px)*COST_BPS_PER_SIDE/10000
                trades.append({"side":side,"entry":entry,"exit":px,"exit_reason":"STOP_LOSS",
                    "entry_date":nxt["date"],"exit_date":nxt["date"],"gross_pnl_per_unit":gross,
                    "net_pnl_per_unit":net,"net_return_pct":net/entry*100,"risk_per_unit":risk,
                    "planned_reward_per_unit":None,"planned_rr":None,"realized_r":net/risk,
                    "stop_price":stop,"target_price":None})
            else: pos={"direction":desired,"side":side,"entry":entry,"risk":risk,"stop":stop,"entry_date":nxt["date"]}
    if pos:
        bar=bars[min(end-1,len(bars)-1)]; px=float(bar["close"])
        gross=px-pos["entry"] if pos["side"]=="LONG" else pos["entry"]-px
        net=gross-(pos["entry"]+px)*COST_BPS_PER_SIDE/10000
        trades.append({"side":pos["side"],"entry":pos["entry"],"exit":px,"exit_reason":"WINDOW_END",
            "entry_date":pos["entry_date"],"exit_date":bar["date"],"gross_pnl_per_unit":gross,
            "net_pnl_per_unit":net,"net_return_pct":net/pos["entry"]*100,"risk_per_unit":pos["risk"],
            "planned_reward_per_unit":None,"planned_rr":None,"realized_r":net/pos["risk"],
            "stop_price":pos["stop"],"target_price":None})
    apply_ruble_risk_budget(trades)
    return trades


def main():
    histories,audits=load_clean_histories()
    combined={v:[] for v in VARIANTS}; windows=[]
    for symbol,bars in sorted(histories.items()):
        split=int(len(bars)*.70); length=len(bars)-split
        if length<60: continue
        from m2_backtest import strategy_positions
        signals=strategy_positions(bars,"donchian_20")
        for w in range(3):
            start=split+length*w//3; end=split+length*(w+1)//3
            if end-start<15: continue
            for v in VARIANTS:
                ts=simulate(bars,signals,start,end,v)
                for n,t in enumerate(ts,1): t.update({"symbol":symbol,"window":w+1,"variant":v,"trade_number":n})
                combined[v].extend(ts)
    summary={v:{**summarize(ts),"by_side":summarize_by_side(ts)} for v,ts in combined.items()}
    report={"run_date":date.today().isoformat(),"experiment":"M3.11 technical exits",
        "research_only":True,"read_only":True,"execution_enabled":False,
        "entry":"Donchian20 signal; identical for all variants",
        "exit_timing":"Technical condition on completed close[t], fill at open[t+1]",
        "initial_stop":"ATR(14) x 1.5 for every trade; stop gaps filled at worse open",
        "variants":list(VARIANTS),"summary":summary,
        "fair_comparison_note":"atr_stop_signal_only is the matched control: same Donchian20 entries, same 1.5x ATR initial stop, same signal-change exit, same costs and execution timing. Technical variants add one technical exit condition to this control. M3.10 baseline_signal_exit has no protective stop and is not a like-for-like comparator.",
        "data_quality":{"clean_instruments":len(histories),"loaded_instruments":len(audits),
            "symbols":sorted(histories)},"trades":[t for ts in combined.values() for t in ts],
        "limitations":["Chronological 70/30 split; OOS 30% divided into three windows.",
            "Pooled trade metrics are not a portfolio equity curve.",
            "No dividends/corporate-action adjustment, borrow costs, taxes or market impact.",
            "ADX/RSI/PSAR use explicit simplified daily-bar implementations; verify robustness before use.",
            "No strategy is promoted automatically."]}
    out=Path("reports"); out.mkdir(exist_ok=True)
    (out/"m3_11_technical_exit_comparison.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    fields=["variant","side","trade_count","win_rate_pct","mean_net_return_pct","median_net_return_pct","profit_factor","expectancy_pct","mean_realized_r","exit_reasons"]
    with (out/"m3_11_technical_exit_summary.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for v,m in summary.items():
            for side in ("ALL","LONG","SHORT"):
                row=m if side=="ALL" else m["by_side"][side]
                w.writerow({"variant":v,"side":side,**{k:row.get(k) for k in fields if k not in ("variant","side")}})
    with (out/"m3_11_technical_exit_journal.csv").open("w",newline="",encoding="utf-8") as f:
        fields2=["symbol","window","variant","trade_number","side","entry_date","exit_date","entry","stop_price","target_price","exit","exit_reason","risk_per_unit","planned_reward_per_unit","planned_rr","gross_pnl_per_unit","net_pnl_per_unit","net_return_pct","realized_r","risk_budget_rub","theoretical_units","position_notional_rub","planned_loss_at_stop_rub_including_costs","planned_profit_at_target_rub_net_estimate","realized_pnl_rub"]
        w=csv.DictWriter(f,fieldnames=fields2,extrasaction="ignore"); w.writeheader(); w.writerows(report["trades"])
    print("M3.11 SUMMARY",json.dumps(summary,ensure_ascii=False))
    print("M3.11 PASS")

if __name__=="__main__": main()
