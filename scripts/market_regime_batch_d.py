#!/usr/bin/env python3
"""Market-regime hypotheses: train-frozen market proxy regimes, LONG/SHORT tests."""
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
LOOKBACK=20
SKIP=5
MIN_CROSS_SECTION=10
PERIODS={"train":("0000-01-01","2024-12-31"),
         "validation_2025":("2025-01-01","2025-12-31"),
         "test_2026_partial":("2026-01-01",None)}
STRATEGIES=("D01_market_trend","D02_sideways_cross_sectional_reversal")

def num(row,key):
    try:
        x=float(row[key])
        return x if math.isfinite(x) else None
    except (KeyError,TypeError,ValueError): return None

def quantile(values,q):
    xs=sorted(values)
    if not xs: raise ValueError("Cannot fit regime thresholds on empty training sample")
    pos=(len(xs)-1)*q
    lo=int(math.floor(pos)); hi=int(math.ceil(pos))
    return xs[lo] if lo==hi else xs[lo]*(hi-pos)+xs[hi]*(pos-lo)

def build_market_proxy(histories):
    daily=defaultdict(list)
    for symbol,rows in histories.items():
        for i in range(1,len(rows)):
            c,p=num(rows[i],"close"),num(rows[i-1],"close")
            if c is not None and p is not None and c>0 and p>0:
                daily[rows[i]["date"]].append(c/p-1)
    dates=sorted(d for d,rs in daily.items() if len(rs)>=MIN_CROSS_SECTION)
    proxy={d:statistics.median(daily[d]) for d in dates}
    return dates,proxy,{d:len(daily[d]) for d in dates}

def rolling_regime_features(dates,proxy):
    out={}
    for i,d in enumerate(dates):
        if i<LOOKBACK: continue
        window=[proxy[x] for x in dates[i-LOOKBACK:i]]
        trend=math.prod(1+x for x in window)-1
        volatility=statistics.pstdev(window)
        out[d]={"market_return_20":trend,"market_volatility_20":volatility}
    return out

def fit_regime_thresholds(features):
    train=[v for d,v in features.items() if d<="2024-12-31"]
    if len(train)<100: raise ValueError(f"Too few train regime observations: {len(train)}")
    trend_strength=[abs(x["market_return_20"]) for x in train]
    vols=[x["market_volatility_20"] for x in train]
    return {"trend_strength_q67":quantile(trend_strength,2/3),
            "volatility_median":statistics.median(vols),
            "train_observations":len(train)}

def classify_regime(feature,thresholds):
    r,v=feature["market_return_20"],feature["market_volatility_20"]
    strength=thresholds["trend_strength_q67"]
    if r<=-strength: trend="down"
    elif r>=strength: trend="up"
    else: trend="sideways"
    return {"trend":trend,"volatility":"high" if v>thresholds["volatility_median"] else "low"}

def rank_cross_section(histories,date_maps,signal_date):
    scores={}
    for symbol,rows in histories.items():
        i=date_maps[symbol].get(signal_date)
        if i is None or i-SKIP-5<0: continue
        now,past=num(rows[i-SKIP],"close"),num(rows[i-SKIP-5],"close")
        if now and past and past>0: scores[symbol]=now/past-1
    if len(scores)<MIN_CROSS_SECTION: return None
    ordered=sorted(scores.items(),key=lambda z:(z[1],z[0]))
    n=max(1,int(len(ordered)*.2))
    return {"top":{s for s,_ in ordered[-n:]},"bottom":{s for s,_ in ordered[:n]},
            "n":len(scores)}

def build_cohorts(histories,horizon,features,thresholds):
    date_maps={s:{r["date"]:i for i,r in enumerate(rows)} for s,rows in histories.items()}
    dates=sorted(set().union(*(set(m) for m in date_maps.values())))
    cohorts=[]
    for offset in range(LOOKBACK+SKIP+5,len(dates)-horizon,horizon):
        d=dates[offset]
        if d not in features: continue
        regime=classify_regime(features[d],thresholds)
        ranking=rank_cross_section(histories,date_maps,d)
        if ranking is None: continue
        selected={
          "D01_market_trend": (set(histories) if regime["trend"]=="up" else set() if regime["trend"]=="sideways" else set(histories)),
          "D02_sideways_cross_sectional_reversal": (ranking["bottom"]|ranking["top"]) if regime["trend"]=="sideways" else set()
        }
        legs={k:[] for k in STRATEGIES}
        for strategy in STRATEGIES:
            for symbol in selected[strategy]:
                i=date_maps[symbol].get(d)
                if i is None or i+1+horizon>=len(histories[symbol]): continue
                rows=histories[symbol]
                entry=num(rows[i+1],"open"); exit_px=num(rows[i+horizon],"close")
                if not entry or not exit_px or entry<=0: continue
                if strategy=="D01_market_trend":
                    direction=1 if regime["trend"]=="up" else -1
                else:
                    direction=1 if symbol in ranking["bottom"] else -1
                legs[strategy].append({"symbol":symbol,"direction":"LONG" if direction==1 else "SHORT",
                    "exit_date":rows[i+horizon]["date"],"gross_return":(exit_px/entry-1)*direction})
        cohorts.append({"signal_date":d,"trend_regime":regime["trend"],
            "volatility_regime":regime["volatility"],"cross_section_n":ranking["n"],
            "strategies":legs})
    return cohorts

def summarize(trades,cost):
    vals=[t["gross_return"]*10000-cost for t in trades]
    if not vals: return {"n":0,"mean_net_bps":None,"median_net_bps":None,
        "win_rate_net_pct":None,"profit_factor_net":None}
    wins=[v for v in vals if v>0]; losses=[v for v in vals if v<0]
    return {"n":len(vals),"mean_net_bps":statistics.fmean(vals),
        "median_net_bps":statistics.median(vals),
        "win_rate_net_pct":statistics.fmean(v>0 for v in vals)*100,
        "profit_factor_net":sum(wins)/abs(sum(losses)) if losses else (None if wins else 0.0)}

def split_cohorts(cohorts,start,end):
    selected=[]
    for c in cohorts:
        trades=[t for leg in c["strategies"].values() for t in leg]
        if not trades: continue
        last_exit=max(t["exit_date"] for t in trades)
        if c["signal_date"]>=start and (end is None or last_exit<=end):
            selected.append(c)
    return selected

def segment_stats(trades):
    by_symbol=defaultdict(list)
    for t in trades: by_symbol[t["symbol"]].append(t)
    symbol_stats={s:summarize(ts,30) for s,ts in by_symbol.items()}
    eligible=[v for v in symbol_stats.values() if v["n"]>=5]
    gross=[t["gross_return"]*10000 for t in trades]
    positive=sum(x for x in gross if x>0)
    top5=sum(sorted((x for x in gross if x>0),reverse=True)[:5])
    return {"by_cost_bps":{str(cost):summarize(trades,cost) for cost in COSTS},
        "symbol_breadth_at_30bps":{"symbols_with_at_least_5_trades":len(eligible),
            "positive_symbols":sum(x["mean_net_bps"]>0 for x in eligible)},
        "top_5_winners_share_of_positive_gross_pnl_pct":top5/positive*100 if positive>0 else None,
        "by_symbol_at_30bps":symbol_stats}

def audit(cohorts):
    result={}
    for period,(start,end) in PERIODS.items():
        cs=split_cohorts(cohorts,start,end)
        result[period]={}
        for strategy in STRATEGIES:
            for regime in ("up","down","sideways"):
                trades=[t for c in cs if c["trend_regime"]==regime
                        for t in c["strategies"][strategy]]
                result[period].setdefault(strategy,{})[regime]=segment_stats(trades)
            for vol in ("low","high"):
                trades=[t for c in cs if c["volatility_regime"]==vol
                        for t in c["strategies"][strategy]]
                result[period][strategy][f"volatility_{vol}"]=segment_stats(trades)
    result["regime_counts"]={}
    for period,(start,end) in PERIODS.items():
        cs=split_cohorts(cohorts,start,end)
        result["regime_counts"][period]={k:sum(c["trend_regime"]==k for c in cs)
            for k in ("up","down","sideways")}
        result["regime_counts"][period].update({
            "volatility_high":sum(c["volatility_regime"]=="high" for c in cs),
            "volatility_low":sum(c["volatility_regime"]=="low" for c in cs)})
    return result

def run(data_dir,calendar_path,out_dir):
    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    dates,proxy,cross_n=build_market_proxy(histories)
    features=rolling_regime_features(dates,proxy)
    thresholds=fit_regime_thresholds(features)
    cohorts_by_h={}
    reports=[]
    for h in HORIZONS:
        cohorts=build_cohorts(histories,h,features,thresholds)
        cohorts_by_h[str(h)]=cohorts
        reports.append({"holding_horizon_sessions":h,"results":audit(cohorts)})
    report={"run_date":date.today().isoformat(),
        "module":"Market Regime Hypotheses Batch D v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily equities snapshot; no candle download",
        "universe":coverage,"market_proxy":{"definition":"cross-sectional median of available per-symbol daily close-to-close returns; at least 10 symbols per date",
            "dates":len(dates),"regime_feature_dates":len(features),
            "min_symbols_per_date":MIN_CROSS_SECTION},
        "regime_method":{"lookback_sessions":LOOKBACK,
            "trend_regimes":"up/down only when absolute trailing 20-session market-proxy return exceeds the train-only 67th percentile of absolute returns; direction follows the sign; sideways otherwise",
            "volatility_regimes":"high if trailing 20-session market-proxy volatility exceeds train median",
            "thresholds_fitted_on_train_only":thresholds},
        "strategies":{
            "D01_market_trend":"Only when market regime is up/down: LONG all eligible instruments in up regime; SHORT all eligible instruments in down regime; flat in sideways.",
            "D02_sideways_cross_sectional_reversal":"Only in sideways regime: rank 5-session individual returns ending 5 sessions before signal; LONG bottom quintile and SHORT top quintile, equal-weighted.",
        },
        "execution":"Signal known at close; enter next available instrument open; exit close after H instrument sessions; rebalance every H union-calendar dates; overlapping cohorts avoided.",
        "cost_stress_round_trip_bps_per_trade":list(COSTS),
        "reports":reports,
        "limitations":["Regime thresholds are fitted only on train period and then frozen for validation/test.",
            "Market proxy is an equal-symbol cross-sectional median, not an official MOEX index; membership and data availability vary over time.",
            "Calendar mapping remains incomplete; union of available instrument dates is used and session alignment is not guaranteed.",
            "2026 is partial and not a blind independent test; exploratory multiple-testing risk remains.",
            "Flat costs are assumptions; spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.",
            "Trade-level conditional results are not a portfolio CAGR or drawdown; no allocation model or simultaneous capital constraint.",
            "39-equity universe may have survivorship bias; futures excluded. Research only; no broker access or live orders."]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"market_regime_batch_d_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"instruments":coverage["instruments"],"thresholds":thresholds,
        "regime_counts":{r["holding_horizon_sessions"]:r["results"]["regime_counts"] for r in reports},
        "summary":[{"h":r["holding_horizon_sessions"],"periods":r["results"]} for r in reports]},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports")
    a=p.parse_args();run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir))
if __name__=="__main__":main()
