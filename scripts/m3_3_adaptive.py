#!/usr/bin/env python3
"""M3.3 adaptive exposure experiments. Research-only; no execution path."""
import json, sys, math
from pathlib import Path
from datetime import date
try:
    from m3_portfolio import common_panel, calc_metrics, target_weights, COST_RATE, load_clean_histories
except ImportError:
    from scripts.m3_portfolio import common_panel, calc_metrics, target_weights, COST_RATE, load_clean_histories


def market_state(histories, indexes, symbols, day):
    breadth_returns = []
    vol_by_symbol = {}
    for symbol in symbols:
        idx = indexes[symbol].get(day)
        if idx is None or idx < 50:
            continue
        bars = histories[symbol]
        ret50 = bars[idx]["close"] / bars[idx-50]["close"] - 1
        breadth_returns.append(ret50)
        daily = [bars[k]["close"] / bars[k-1]["close"] - 1
                 for k in range(idx-19, idx+1)]
        avg = sum(daily) / len(daily)
        vol_by_symbol[symbol] = math.sqrt(sum((x-avg)**2 for x in daily) / len(daily))
    breadth = (sum(x > 0 for x in breadth_returns) / len(breadth_returns)
               if breadth_returns else None)
    median_vol = (sorted(vol_by_symbol.values())[len(vol_by_symbol)//2]
                  if vol_by_symbol else None)
    return breadth, vol_by_symbol, median_vol


def exposure_for_breadth(breadth):
    """Predeclared coarse exposure bands; not optimized on full-sample returns."""
    if breadth is None or breadth < 0.40:
        return 0.25
    if breadth < 0.55:
        return 0.60
    return 1.00


def evaluate(histories, start_i, end_i, mode):
    symbols = sorted(histories)
    dates, prices = common_panel(histories)
    indexes = {s: {b["date"]: i for i, b in enumerate(histories[s])} for s in symbols}
    returns, turnovers, holdings = [], [], []
    previous = {}
    breadth_observations = []
    exposures = []
    for i in range(start_i, min(end_i, len(dates)-1)):
        day, next_day = dates[i], dates[i+1]
        base = target_weights(symbols, histories, indexes, day)
        breadth, vol_by_symbol, median_vol = market_state(histories, indexes, symbols, day)
        target = dict(base)
        exposure = 1.0
        if mode == "breadth_55":
            exposure = 1.0 if breadth is not None and breadth >= 0.55 else 0.0
        elif mode == "breadth_volatility":
            if breadth is None or breadth < 0.55:
                target = {}
            else:
                target = {s:w for s,w in target.items()
                          if s in vol_by_symbol and median_vol is not None
                          and vol_by_symbol[s] <= median_vol}
        elif mode == "graduated_cash":
            exposure = exposure_for_breadth(breadth)
        elif mode != "baseline":
            raise ValueError(f"Unknown M3.3 mode: {mode}")
        if mode in ("breadth_55", "graduated_cash"):
            target = {s:w*exposure for s,w in target.items()}
        turnover = sum(abs(target.get(s,0.0)-previous.get(s,0.0)) for s in symbols)
        gross = sum(target.get(s,0.0)*(prices[s][next_day]/prices[s][day]-1)
                    for s in symbols)
        returns.append(gross-turnover*COST_RATE)
        turnovers.append(turnover)
        holdings.append(sum(w > 0 for w in target.values()))
        previous = target
        if breadth is not None:
            breadth_observations.append(breadth)
        exposures.append(sum(target.values()))
    metrics = calc_metrics(returns, turnovers, holdings)
    metrics["average_gross_exposure"] = round(sum(exposures)/len(exposures), 4)
    metrics["average_market_breadth"] = (round(sum(breadth_observations)/len(breadth_observations),4)
                                         if breadth_observations else None)
    return metrics, returns, turnovers, holdings


def main():
    histories, _ = load_clean_histories()
    if len(histories) < 3:
        raise RuntimeError("Need at least 3 clean histories for M3.3")
    dates, _ = common_panel(histories)
    n = len(dates)
    if n < 300:
        raise RuntimeError(f"Need >=300 common dates; got {n}")
    variants = [("baseline","baseline"),("breadth_55","breadth_55"),
                ("breadth_plus_volatility","breadth_volatility"),
                ("graduated_cash","graduated_cash")]
    windows = []
    combined = {name:[[],[],[]] for name,_ in variants}
    for k in range(3):
        start, end = (n*k)//3, (n*(k+1))//3
        row = {"window":k+1,"start":dates[start],"end":dates[end-1],"variants":{}}
        for name, mode in variants:
            metrics, rs, ts, hs = evaluate(histories,start,end,mode)
            row["variants"][name] = metrics
            combined[name][0].extend(rs); combined[name][1].extend(ts); combined[name][2].extend(hs)
        windows.append(row)
    aggregate = {name:calc_metrics(*values) for name,values in combined.items()}
    report = {
      "run_date":date.today().isoformat(),"research_only":True,"execution_enabled":False,
      "source":"public MOEX ISS daily candles","sample_symbols":sorted(histories),
      "calendar":{"start":dates[0],"end":dates[-1],"common_dates":n},
      "method":{
        "design":"Three chronological non-overlapping out-of-sample windows. Each window starts flat; indicators use only data available through the signal close. Full prior history is retained for warm-up.",
        "base_strategy":"M3 Donchian20 long-only selection, 20-observation momentum ranking, up to 10 holdings, max 10% per instrument.",
        "variants":{
          "baseline":"Unchanged M3 baseline.",
          "breadth_55":"Invest only when at least 55% of instruments with 50-observation history have positive trailing 50-observation returns; otherwise hold cash.",
          "breadth_plus_volatility":"Require breadth >=55%, then exclude selected holdings whose 20-observation realized volatility is above the cross-sectional median.",
          "graduated_cash":"Scale base target weights to 25% gross exposure below 40% breadth, 60% from 40% to below 55%, and 100% at/above 55%."
        },
        "thresholds":"Predeclared coarse thresholds; no full-sample parameter optimization.",
        "costs":"Same 5 bps fee + 5 bps slippage per absolute weight turnover.",
        "limitations":["31-instrument quality-approved sample only.","Raw prices; corporate actions and dividends unverified.","No market impact, taxes, financing, borrow, or cash yield modeled.","Three OOS windows are limited evidence, not proof of future performance."]
      },
      "aggregate_oos":aggregate,"windows":windows
    }
    Path("reports").mkdir(exist_ok=True)
    Path("reports/m3_3_adaptive.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    print("M3.3 RESULT: PASS")
if __name__=="__main__":
    try: main()
    except Exception as exc:
        print(f"M3.3 FAIL: {type(exc).__name__}: {exc}",file=sys.stderr)
        raise
