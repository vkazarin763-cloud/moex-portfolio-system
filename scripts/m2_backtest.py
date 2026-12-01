#!/usr/bin/env python3
"""M2 deterministic strategy research on public MOEX ISS daily candles.

Exploratory only: no broker access, orders, portfolio sizing, or live trading.
Short results are hypothetical and do not imply that a stock is borrowable.
"""
from __future__ import annotations
import csv, json, math, ssl, urllib.parse, urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any

BASE = "https://iss.moex.com/iss"
LOOKBACK_DAYS = 1095
MAX_INSTRUMENTS = 40
MIN_BARS = 500
FEE_BPS = 5.0
SLIPPAGE_BPS = 5.0
SHORT_MODE = "hypothetical"
LARGE_CLOSE_MOVE = 0.30
LARGE_INTRADAY_RANGE = 0.40


def audit_price_data(symbol: str, bars: list[dict[str, Any]]) -> dict[str, Any]:
    """Flag suspicious raw candles for review; do not silently discard a symbol."""
    events = []
    weekend_dates = []
    long_gaps = []
    for i, b in enumerate(bars):
        try:
            if date.fromisoformat(str(b.get("date"))).weekday() >= 5:
                weekend_dates.append(b.get("date"))
        except (TypeError, ValueError):
            pass
        if i:
            try:
                gap_days=(date.fromisoformat(str(b.get("date")))-date.fromisoformat(str(bars[i-1].get("date")))).days
                if gap_days > 10:
                    long_gaps.append({"previous_date":bars[i-1].get("date"),"date":b.get("date"),"calendar_days":gap_days})
                    events.append({"date":b.get("date"),"previous_date":bars[i-1].get("date"),
                        "severity":"review","reason":"long_observation_gap","calendar_days":gap_days})
            except (TypeError, ValueError):
                pass
        o, h, l, c = (float(b[k]) for k in ("open", "high", "low", "close"))
        if min(o, h, l, c) <= 0 or l > min(o, c) or h < max(o, c) or l > h:
            events.append({"date": b.get("date"), "severity": "high", "reason": "invalid_ohlc"})
            continue
        intraday = h / l - 1
        if intraday > LARGE_INTRADAY_RANGE:
            events.append({"date": b.get("date"), "severity": "review", "reason": "large_intraday_range", "range_pct": round(intraday * 100, 2)})
        if i:
            prev = float(bars[i - 1]["close"])
            move = c / prev - 1 if prev > 0 else 0
            if abs(move) > LARGE_CLOSE_MOVE:
                events.append({"date": b.get("date"), "previous_date": bars[i - 1].get("date"), "severity": "review", "reason": "large_close_move", "move_pct": round(move * 100, 2)})
    return {"symbol": symbol, "status": "review_required" if events else "no_flags",
        "bars_checked": len(bars), "event_count": len(events), "events": events,
        "calendar_observations":{"weekend_dated_candle_count":len(weekend_dates),
            "weekend_dated_candle_dates":weekend_dates,
            "long_gap_count":len(long_gaps),"long_gaps":long_gaps,
            "note":"Weekend-dated candles are reported but not automatically removed because MOEX has special weekend sessions. Gaps over ten calendar days require review; shorter gaps can be normal exchange holidays."}}
class IssError(RuntimeError):
    pass

def get_json(path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    q={"iss.meta":"off"}
    if params: q.update(params)
    req=urllib.request.Request(f"{BASE}{path}?{urllib.parse.urlencode(q)}",
        headers={"User-Agent":"moex-portfolio-system-m2-backtest/0.1"})
    last_error = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req,timeout=30,context=ssl.create_default_context()) as r:
                data=json.loads(r.read().decode("utf-8"))
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError,
                json.JSONDecodeError) as exc:
            last_error = exc
            if attempt < 3:
                import time
                time.sleep(1.5 * (attempt + 1))
    else:
        raise IssError(f"ISS request failed after 4 attempts: {type(last_error).__name__}: {last_error}") from last_error
    if not isinstance(data,dict): raise IssError("Unexpected ISS response")
    return data

def table_rows(payload:dict[str,Any], block:str)->list[dict[str,Any]]:
    table=payload.get(block)
    if not isinstance(table,dict) or not isinstance(table.get("columns"),list) or not isinstance(table.get("data"),list):
        raise IssError(f"Invalid ISS table: {block}")
    return [dict(zip(table["columns"],r)) for r in table["data"] if isinstance(r,list)]

def load_candidates()->list[dict[str,Any]]:
    path=Path("reports/m1_universe.json")
    if not path.exists(): raise RuntimeError("M1 report missing; run M1 scan first")
    report=json.loads(path.read_text(encoding="utf-8"))
    candidates=[x for x in report.get("eligible",[]) if x.get("category")=="share"]
    # Prefer instruments with higher recent average share volume; this is only a
    # provisional filter, not a comparable liquidity measure across asset classes.
    candidates.sort(key=lambda x:float(x.get("avg_daily_turnover",0)),reverse=True)
    return candidates

def load_history(item:dict[str,Any])->list[dict[str,Any]]:
    path=(f"/engines/{item['engine']}/markets/{item['market']}/boards/{item['board']}"
          f"/securities/{urllib.parse.quote(item['symbol'],safe='')}/candles.json")
    start_date=(date.today()-timedelta(days=LOOKBACK_DAYS)).isoformat()
    end_date=date.today().isoformat()
    all_rows=[]; offset=0
    while True:
        payload=get_json(path,{"from":start_date,"till":end_date,"interval":"24",
            "candles.columns":"begin,open,high,low,close,volume","candles.limit":"500","start":str(offset)})
        batch=table_rows(payload,"candles")
        if not batch: break
        all_rows.extend(batch); offset+=len(batch)
        if len(batch)<500: break
        if offset>=5000: break
    clean=[]
    for r in all_rows:
        try:
            day=str(r["begin"])[:10]; o,h,l,c,v=map(float,(r["open"],r["high"],r["low"],r["close"],r.get("volume") or 0))
            if not day or min(o,h,l,c)<=0 or l>min(o,c) or h<max(o,c) or l>h or v<0: continue
            clean.append({"date":day,"open":o,"high":h,"low":l,"close":c,"volume":v})
        except (KeyError,TypeError,ValueError):
            continue
    clean.sort(key=lambda x:x["date"])
    dates=[r["date"] for r in clean]
    if len(dates)!=len(set(dates)):
        raise IssError("Duplicate daily candle dates for "+item["symbol"])
    return clean

def mean(xs:list[float])->float:
    return sum(xs)/len(xs) if xs else 0.0

def sma(values:list[float], end:int, window:int)->float:
    return mean(values[end-window+1:end+1])

def strategy_positions(bars:list[dict[str,Any]], name:str)->list[int]:
    closes=[b["close"] for b in bars]; highs=[b["high"] for b in bars]; lows=[b["low"] for b in bars]
    pos=[0]*len(bars)
    for i in range(len(bars)):
        if name=="sma_trend":
            if i>=49: pos[i]=1 if sma(closes,i,20)>sma(closes,i,50) else -1
        elif name=="donchian_20":
            if i>=20:
                upper=max(highs[i-20:i]); lower=min(lows[i-20:i])
                pos[i]=1 if closes[i]>upper else (-1 if closes[i]<lower else (pos[i-1] if i else 0))
        elif name=="mean_reversion":
            if i>=20:
                window=closes[i-19:i+1]; avg=mean(window)
                variance=mean([(x-avg)**2 for x in window]); sd=math.sqrt(variance)
                z=(closes[i]-avg)/sd if sd>0 else 0
                pos[i]=1 if z<=-1.5 else (-1 if z>=1.5 else (0 if abs(z)<0.4 else pos[i-1]))
        else: raise ValueError(f"Unknown strategy: {name}")
    return pos

def evaluate(bars:list[dict[str,Any]], positions:list[int], start:int, end:int|None=None)->dict[str,Any]:
    # Signal at close[t] is applied to close[t] -> close[t+1], never to prior data.
    # end is an exclusive candle index; returns stay entirely inside [start, end).
    daily=[]; changes=0; prev=0
    cost_rate=(FEE_BPS+SLIPPAGE_BPS)/10000.0
    end_exclusive=min(len(bars), end if end is not None else len(bars))
    for i in range(max(start,0),end_exclusive-1):
        p=positions[i]
        gross=bars[i+1]["close"]/bars[i]["close"]-1
        turnover=abs(p-prev)
        net=p*gross-turnover*cost_rate
        daily.append(net)
        if turnover: changes+=1
        prev=p
    if not daily: return {"observations":0,"total_return":0,"cagr":0,"max_drawdown":0,"sharpe":0,"position_changes":0}
    equity=1.0; peak=1.0; maxdd=0.0
    for r in daily:
        equity*=1+r; peak=max(peak,equity); maxdd=min(maxdd,equity/peak-1)
    avg=mean(daily); variance=mean([(x-avg)**2 for x in daily]); sd=math.sqrt(variance)
    sharpe=(avg/sd*math.sqrt(252)) if sd>0 else 0.0
    years=len(daily)/252
    cagr=(equity**(1/years)-1) if years>0 and equity>0 else -1.0
    return {"observations":len(daily),"total_return":round(equity-1,6),
        "cagr":round(cagr,6),"max_drawdown":round(maxdd,6),"sharpe":round(sharpe,4),
        "position_changes":changes}

def backtest(bars:list[dict[str,Any]])->list[dict[str,Any]]:
    split=int(len(bars)*0.7)
    if split<60 or len(bars)-split<30: return []
    output=[]
    benchmark=evaluate(bars,[1]*len(bars),split)
    output.append({"strategy":"buy_hold","split_date":bars[split]["date"],**benchmark})
    for name in ("sma_trend","donchian_20","mean_reversion"):
        positions=strategy_positions(bars,name)
        metrics=evaluate(bars,positions,split)
        output.append({"strategy":name,"split_date":bars[split]["date"],**metrics})
    return output

def build_ranking_summary(results:list[dict[str,Any]])->dict[str,Any]:
    """Summarize only instruments whose raw-price audit has no unresolved flags."""
    eligible=[r for r in results if r.get("data_quality_status")=="no_flags"]
    quarantined=sorted({r["symbol"] for r in results if r.get("data_quality_status")=="review_required"})
    strategies={}
    for name in sorted({r["strategy"] for r in eligible}):
        rows=[r for r in eligible if r["strategy"]==name]
        returns=sorted(float(r["total_return"]) for r in rows)
        median=(returns[(len(returns)-1)//2]+returns[len(returns)//2])/2 if returns else 0.0
        strategies[name]={
            "instrument_count":len(rows),
            "mean_total_return":round(mean(returns),6) if returns else None,
            "median_total_return":round(median,6) if returns else None,
            "positive_instruments":sum(x>0 for x in returns),
            "mean_max_drawdown":round(mean([float(r["max_drawdown"]) for r in rows]),6) if rows else None,
            "mean_sharpe":round(mean([float(r["sharpe"]) for r in rows]),4) if rows else None,
        }
    return {
        "policy":"Only no_flags instruments are included in strategy ranking. review_required instruments remain in raw results but are quarantined pending manual review.",
        "eligible_instrument_count":len({r["symbol"] for r in eligible}),
        "quarantined_instruments":quarantined,
        "quarantined_instrument_count":len(quarantined),
        "strategies":strategies,
    }


def main()->int:
    all_candidates=load_candidates()
    if not all_candidates: raise RuntimeError("No M1-eligible shares available for M2")
    candidates=all_candidates[:MAX_INSTRUMENTS]
    results=[]; used=[]; quality=[]; skipped_history=0; skipped_split=0
    print("M2 BACKTEST — PUBLIC ISS / READ ONLY / NO ORDERS")
    print(f"M1-eligible share candidates: {len(all_candidates)}")
    print(f"Selected for M2 history probe: {len(candidates)} (cap {MAX_INSTRUMENTS})")
    for item in candidates:
        bars=load_history(item)
        if len(bars)<MIN_BARS:
            skipped_history+=1
            print(f"SKIP {item['symbol']}: only {len(bars)} valid daily bars")
            continue
        quality_row=audit_price_data(item["symbol"],bars)
        quality.append(quality_row)
        tests=backtest(bars)
        if not tests: 
            skipped_split+=1
            print(f"SKIP {item['symbol']}: insufficient chronological train/test history")
            continue
        used.append({"symbol":item["symbol"],"bars":len(bars),"first_date":bars[0]["date"],"last_date":bars[-1]["date"]})
        for row in tests:
            results.append({"symbol":item["symbol"],"data_quality_status":quality_row["status"],
                "ranking_eligible":quality_row["status"]=="no_flags",**row})
            print(json.dumps({"symbol":item["symbol"],**row},ensure_ascii=False))
    if not results: raise RuntimeError("No instruments had enough valid history for M2")
    out=Path("reports"); out.mkdir(exist_ok=True)
    report={"run_date":date.today().isoformat(),"source":BASE,"read_only":True,
        "short_mode":SHORT_MODE,"short_note":"SHORT performance is hypothetical; stock borrow/short availability is not verified.",
        "cost_assumptions":{"fee_bps_per_position_change":FEE_BPS,"slippage_bps_per_position_change":SLIPPAGE_BPS},
        "data_notes":["Daily raw ISS candles; corporate-action/dividend adjustment not verified.",
          "Chronological 70/30 split; metrics are reported only on the later 30% test segment.",
          "Signals use information available at close and returns begin after that close.",
          "This is a research baseline, not a production-grade backtest."],
        "selection":{"m1_eligible_share_candidates":len(all_candidates),
            "m2_selected_for_history_probe":len(candidates),
            "m2_not_selected_due_to_cap":max(0,len(all_candidates)-len(candidates)),
            "m2_used_in_backtest":len(used),
            "skipped_insufficient_history":skipped_history,
            "skipped_insufficient_train_test_split":skipped_split},
        "benchmark_note":"buy_hold is long-only and uses the same out-of-sample window and transaction-cost assumptions.",
        "ranking":build_ranking_summary(results),
        "instruments":used,"results":results}
    (out/"m2_backtest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    with (out/"m2_backtest.csv").open("w",newline="",encoding="utf-8") as f:
        fields=["symbol","data_quality_status","ranking_eligible","strategy","split_date","observations","total_return","cagr","max_drawdown","sharpe","position_changes"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(results)
    report["data_quality_note"]="Flags are triage only, not proof of bad data or corporate actions. Flagged instruments remain in raw results and require review before ranking."
    report["data_quality_counts"]={"instruments_checked":len(quality),"review_required":sum(x["status"]=="review_required" for x in quality),"no_flags":sum(x["status"]=="no_flags" for x in quality)}
    (out/"m2_backtest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    with (out/"m2_data_quality.json").open("w",encoding="utf-8") as f:
        json.dump({"run_date":date.today().isoformat(),"source":BASE,"thresholds":{"close_move_pct_gt":30,"high_low_range_pct_gt":40},"interpretation":"Manual review flags only; corporate actions are not identified.","instruments":quality},f,ensure_ascii=False,indent=2)
    with (out/"m2_data_quality.csv").open("w",newline="",encoding="utf-8") as f:
        fields=["symbol","status","bars_checked","event_count"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows([{k:x[k] for k in fields} for x in quality])
    print("DATA QUALITY:",report["data_quality_counts"])
    print(f"RESULT: PASS — {len(used)} instruments, {len(results)} out-of-sample strategy runs")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
