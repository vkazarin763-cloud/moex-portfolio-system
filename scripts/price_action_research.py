#!/usr/bin/env python3
"""Preregistered OHLC-only strategy research. Read-only; no broker access."""
from __future__ import annotations
import csv, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path

POOL = json.loads(Path("config/price_action_strategy_pool.json").read_text(encoding="utf-8"))
COSTS_BPS = (5, 10, 20)
PERIODS = {
    "train": ("2022-10-24", "2024-12-31"),
    "validation": ("2025-01-01", "2025-12-31"),
    "untouched_test": ("2026-01-01", "2099-12-31"),
}
HOLD = {
    "failed_range_breakout": 5, "range_expansion_breakout": 5,
    "opening_gap_fade": 1, "opening_gap_continuation": 2,
    "inside_bar_release": 5, "two_bar_swing_reversal": 3,
    "close_location_reversal": 3, "multi_bar_exhaustion": 3,
}

def read_calendar(path):
    doc=json.loads(path.read_text(encoding="utf-8"))
    return doc.get("date_mapping",{}), doc

def load_daily(path, mapping):
    raw=list(csv.DictReader(path.open(newline="",encoding="utf-8")))
    parsed=[]; seen=set(); invalid=duplicates=unmapped=weekend_skipped=0
    for x in raw:
        try:
            stamp=x["begin"].strip(); d=date.fromisoformat(stamp[:10]).isoformat()
            o,h,l,c=[float(x[k]) for k in ("open","high","low","close")]
            if not all(math.isfinite(v) and v>0 for v in (o,h,l,c)) or l>min(o,c) or h<max(o,c) or l>h: raise ValueError()
        except Exception:
            invalid+=1; continue
        mapped=mapping.get(d)
        if mapped is None:
            unmapped+=1
            if date.fromisoformat(d).weekday()>=5:
                weekend_skipped+=1; continue
            mapped=d
        if stamp in seen:
            duplicates+=1; continue
        seen.add(stamp)
        parsed.append({"date":mapped,"begin":stamp,"open":o,"high":h,"low":l,"close":c})
    parsed.sort(key=lambda z:z["begin"])
    # Aggregate intraday records into one daily OHLC session.
    groups=defaultdict(list)
    for x in parsed: groups[x["date"]].append(x)
    out=[]
    for d,items in sorted(groups.items()):
        items.sort(key=lambda z:z["begin"])
        out.append({"date":d,"open":items[0]["open"],"high":max(z["high"] for z in items),
                    "low":min(z["low"] for z in items),"close":items[-1]["close"]})
    return out,{"raw":len(raw),"invalid":invalid,"duplicates":duplicates,
                "unmapped":unmapped,"unmapped_weekend_skipped":weekend_skipped}

def signals(rows, sid):
    out=[None]*len(rows)
    for i in range(3,len(rows)-1):
        p=rows[i-1]; cur=rows[i]; prior=rows[max(0,i-20):i]
        direction=0
        if sid=="failed_range_breakout" and len(prior)==20:
            lo=min(x["low"] for x in prior); hi=max(x["high"] for x in prior)
            if cur["low"]<lo and cur["close"]>lo: direction=1
            elif cur["high"]>hi and cur["close"]<hi: direction=-1
        elif sid=="range_expansion_breakout" and len(prior)==20:
            med=statistics.median(x["high"]-x["low"] for x in prior)
            if cur["high"]-cur["low"]>med:
                if cur["close"]>max(x["high"] for x in prior): direction=1
                elif cur["close"]<min(x["low"] for x in prior): direction=-1
        elif sid=="opening_gap_fade":
            gap=cur["open"]/p["close"]-1
            if gap<=-.01 and cur["close"]>cur["open"]: direction=1
            elif gap>=.01 and cur["close"]<cur["open"]: direction=-1
        elif sid=="opening_gap_continuation":
            gap=cur["open"]/p["close"]-1; span=max(cur["high"]-cur["low"],1e-12)
            if gap>=.01 and (cur["high"]-cur["close"])/span<=.20: direction=1
            elif gap<=-.01 and (cur["close"]-cur["low"])/span<=.20: direction=-1
        elif sid=="inside_bar_release":
            mother=rows[i-2]; inside=rows[i-1]
            if inside["high"]<=mother["high"] and inside["low"]>=mother["low"]:
                if cur["close"]>inside["high"]: direction=1
                elif cur["close"]<inside["low"]: direction=-1
        elif sid=="two_bar_swing_reversal":
            if cur["low"]<p["low"] and cur["close"]>p["high"]: direction=1
            elif cur["high"]>p["high"] and cur["close"]<p["low"]: direction=-1
        elif sid=="close_location_reversal":
            span=max(p["high"]-p["low"],1e-12)
            if (p["close"]-p["low"])/span<=.10 and cur["low"]<p["low"] and cur["close"]>p["close"]: direction=1
            elif (p["high"]-p["close"])/span<=.10 and cur["high"]>p["high"] and cur["close"]<p["close"]: direction=-1
        elif sid=="multi_bar_exhaustion":
            base=rows[i-3]["close"]; move=cur["close"]/base-1 if base else 0
            if move<=-.04 and cur["close"]>p["high"]: direction=1
            elif move>=.04 and cur["close"]<p["low"]: direction=-1
        if direction:
            out[i]={"direction":direction,"stop":cur["low"] if direction>0 else cur["high"]}
    return out

def trades_for(rows, sigs, sid, direction, cost_bps, start, end):
    """Create non-overlapping trades wholly contained inside the requested period."""
    trades=[]; i=0; hold=HOLD[sid]; cost=cost_bps/10000
    end_indices=[j for j,x in enumerate(rows) if x["date"]<=end]
    if not end_indices: return trades
    period_end_i=max(end_indices)
    while i<period_end_i:
        s=sigs[i]
        if not s or s["direction"]!=direction or not (start<=rows[i]["date"]<=end):
            i+=1; continue
        entry_i=i+1
        if entry_i>period_end_i: break
        entry=rows[entry_i]["open"]; stop=s["stop"]
        if entry<=0: i+=1; continue
        exit_i=min(entry_i+hold,period_end_i); exit_px=rows[exit_i]["open"]; reason="time"
        if exit_i<=entry_i:
            i+=1; continue
        for j in range(entry_i,exit_i):
            bar=rows[j]
            hit=(direction>0 and bar["low"]<=stop) or (direction<0 and bar["high"]>=stop)
            if hit:
                # With daily OHLC, intraday order is unknown. A gap through the stop
                # fills at the open; otherwise assume the stop level was executable.
                exit_px=(min(bar["open"],stop) if direction>0 else max(bar["open"],stop))
                exit_i=j; reason="structural_stop"; break
        # Mark-to-market returns from entry open to each subsequent open, including
        # the partial final move to a stop fill when a stop is touched intraday.
        path=[]
        for k in range(entry_i,exit_i):
            path.append(direction*(rows[k+1]["open"]/rows[k]["open"]-1))
        if reason=="structural_stop":
            path.append(direction*(exit_px/rows[exit_i]["open"]-1))
        if not path:
            i+=1; continue
        path[0]=(1+path[0])*(1-cost)-1
        path[-1]=(1+path[-1])*(1-cost)-1
        net=1.0
        for r in path: net*=max(1+r,1e-12)
        net-=1.0
        gross=direction*(exit_px/entry-1)
        trades.append({"signal_date":rows[i]["date"],"entry_date":rows[entry_i]["date"],
                       "exit_date":rows[exit_i]["date"],"net_return":net,"gross_return":gross,
                       "equity_returns":path,"reason":reason})
        i=max(exit_i,i+1)
    return trades

def metrics(trades, start, end):
    if not trades: return {"trades":0,"total_return_pct":0.0,"cagr_pct":None,"max_drawdown_pct":0.0,
                           "win_rate_pct":None,"profit_factor":None,"max_single_trade_loss_pct":None}
    eq=peak=1.0; dd=0.0; wins=0; gp=gl=0.0
    for t in trades:
        r=t["net_return"]
        if r>0: wins+=1; gp+=r
        elif r<0: gl+=abs(r)
        for bar_return in t.get("equity_returns",[r]):
            eq*=max(1+bar_return,1e-12); peak=max(peak,eq); dd=min(dd,eq/peak-1)
    days=max((date.fromisoformat(end)-date.fromisoformat(start)).days,1)
    years=days/365.25
    cagr=(eq**(1/years)-1)*100 if eq>0 else None
    return {"trades":len(trades),"total_return_pct":(eq-1)*100,"cagr_pct":cagr,
            "max_drawdown_pct":dd*100,"max_single_trade_loss_pct":min(x["net_return"] for x in trades)*100,
            "win_rate_pct":wins/len(trades)*100,
            "profit_factor":gp/gl if gl else (None if gp==0 else "inf")}

def main():
    data=Path("reports/multi_timeframe_candles")
    mapping,cal=read_calendar(Path("reports/moex_stock_calendar.json"))
    all_results=[]; audit={}
    for f in sorted(data.glob("*_daily.csv")):
        symbol=f.name[:-10]
        rows,a=load_daily(f,mapping); audit[symbol]=a
        if a["invalid"] or a["duplicates"] or len(rows)<100: continue
        for st in POOL["strategies"]:
            sid=st["id"]; sigs=signals(rows,sid)
            for direction in (1,-1):
                dname="LONG" if direction==1 else "SHORT"
                for bps in COSTS_BPS:
                    for pname,(lo,hi) in PERIODS.items():
                        eligible=[x["date"] for x in rows if lo<=x["date"]<=hi]
                        if not eligible: continue
                        start,end=max(lo,eligible[0]),min(hi,eligible[-1])
                        ts=trades_for(rows,sigs,sid,direction,bps,start,end)
                        m=metrics(ts,start,end)
                        all_results.append({"symbol":symbol,"strategy":sid,"direction":dname,
                            "period":pname,"cost_bps_per_side":bps,"start":start,"end":end,**m})
    if not all_results: raise SystemExit("No eligible daily price-action results.")
    # Aggregate by strategy, direction, period and cost using median per-instrument metrics.
    groups=defaultdict(list)
    for r in all_results: groups[(r["strategy"],r["direction"],r["period"],r["cost_bps_per_side"])].append(r)
    summary=[]
    for key,rs in sorted(groups.items()):
        cagr=[x["cagr_pct"] for x in rs if isinstance(x["cagr_pct"],(int,float))]
        active=[x for x in rs if x["trades"]>0]
        summary.append({"strategy":key[0],"direction":key[1],"period":key[2],"cost_bps_per_side":key[3],
            "instruments":len(rs),"active_instruments":len(active),
            "positive_instruments":sum(x["total_return_pct"]>0 for x in rs),
            "median_total_return_pct":statistics.median(x["total_return_pct"] for x in rs),
            "median_cagr_pct":statistics.median(cagr) if cagr else None,
            "median_max_drawdown_pct":statistics.median(x["max_drawdown_pct"] for x in active) if active else None,
            "median_worst_trade_pct":statistics.median(x["max_single_trade_loss_pct"] for x in active if x["max_single_trade_loss_pct"] is not None) if any(x["max_single_trade_loss_pct"] is not None for x in active) else None,
            "total_trades":sum(x["trades"] for x in rs)})
    report={"run_date":date.today().isoformat(),"read_only":True,"live_trading":False,"broker_access":False,
        "strategy_pool":"config/price_action_strategy_pool.json","strategy_count":len(POOL["strategies"]),
        "timeframe":"daily only; hourly deferred because session mapping and intraday execution need a separate audit",
        "data_source":"existing persisted MOEX candle release; no historical candle download",
        "calendar_coverage_complete":bool(cal.get("coverage_complete",False)),
        "unmapped_calendar_dates":cal.get("unmapped_calendar_dates"),
        "calendar_policy":"official date mapping when present; weekday source-date fallback otherwise; unmapped weekends excluded",
        "execution":"signal at completed daily close; enter next daily open; fixed structural stop from signal bar; maximum holding period fixed per strategy",
        "costs":"5, 10 and 20 basis points per side, charged on entry and exit",
        "periods":{"train":"2022-10-24..2024-12-31","validation":"2025-01-01..2025-12-31","untouched_test":"2026-01-01..latest stored session (partial year)"},"hold_bars":HOLD,"audit":audit,"summary":summary,"instrument_results":all_results,
        "limitations":["2026 test is partial and annualized return is provisional.",
        "Historical calendar mapping is incomplete; fallback weekday dates are provisional.",
        "Daily OHLC cannot resolve intraday stop ordering; conservative stop fill assumption used.",
        "No volume/order-book data, dividends/corporate actions, short borrow, financing, taxes or market impact.",
        "Universe is bounded stored stock sample and may have survivorship bias.",
        "This is research only, not a live-trading recommendation."]}
    out=Path("reports"); out.mkdir(exist_ok=True)
    (out/"price_action_research.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    for name,rows in (("price_action_research_instruments.csv",all_results),("price_action_research_summary.csv",summary)):
        with (out/name).open("w",newline="",encoding="utf-8") as h:
            w=csv.DictWriter(h,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print(json.dumps({"instruments":len(audit),"result_rows":len(all_results),"summary_rows":len(summary),
                      "calendar_complete":cal.get("coverage_complete",False)},ensure_ascii=False))
if __name__=="__main__": main()
