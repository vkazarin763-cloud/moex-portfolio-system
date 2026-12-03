#!/usr/bin/env python3
"""Read-only MOEX price forecasts. No broker access or order execution."""
from __future__ import annotations
import argparse, csv, json, math, statistics
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.multi_timeframe_strategy_research import load_calendar, read_rows, merge_daily_sessions
except ModuleNotFoundError:
    from multi_timeframe_strategy_research import load_calendar, read_rows, merge_daily_sessions

HORIZONS = (1, 3, 5, 10)
TRAIN_END, VAL_START, VAL_END, TEST_START = "2024-12-31", "2025-01-01", "2025-12-31", "2026-01-01"
FLAT_BAND = 0.001

def features(rows: list[dict[str, Any]], i: int) -> dict[str, float]:
    c, p = float(rows[i]["close"]), float(rows[i-1]["close"])
    if c <= 0 or p <= 0: raise ValueError("Non-positive close")
    closes = [float(x["close"]) for x in rows]
    highs = [float(x["high"]) for x in rows]
    lows = [float(x["low"]) for x in rows]
    bar = rows[i]; span = max(float(bar["high"])-float(bar["low"]), 1e-12)
    f = {f"return_{n}": c/closes[i-n]-1 for n in (1,2,3,5,10,20)}
    f.update({
        "body_pct": (float(bar["close"])-float(bar["open"]))/p,
        "range_pct": span/p,
        "upper_wick_pct": (float(bar["high"])-max(float(bar["open"]),c))/p,
        "lower_wick_pct": (min(float(bar["open"]),c)-float(bar["low"]))/p,
        "gap_pct": float(bar["open"])/p-1,
        "close_location": (c-float(bar["low"]))/span,
    })
    rets=[closes[j]/closes[j-1]-1 for j in range(i-19,i+1)]
    for n in (5,10,20):
        f[f"volatility_{n}"]=statistics.pstdev(rets[-n:])
        f[f"range_mean_{n}"]=statistics.fmean((float(rows[j]["high"])-float(rows[j]["low"]))/closes[j-1] for j in range(i-n+1,i+1))
        f[f"distance_high_{n}"]=c/max(highs[i-n+1:i+1])-1
        f[f"distance_low_{n}"]=c/min(lows[i-n+1:i+1])-1
    vols=[max(float(rows[j].get("volume",0)),0) for j in range(i-20,i)]
    med=statistics.median(vols)
    f["volume_ratio_20"]=max(float(bar.get("volume",0)),0)/med-1 if med>0 else 0.0
    return f

def make_samples(rows, symbol, horizon):
    out=[]
    for i in range(20,len(rows)-horizon):
        px=float(rows[i]["close"]); target=float(rows[i+horizon]["close"])
        if px<=0 or target<=0: continue
        out.append({"symbol":symbol,"sample_date":rows[i]["date"],"target_date":rows[i+horizon]["date"],
                    "price":px,"actual_price":target,"y":target/px-1,"x":features(rows,i)})
    return out

def split_samples(samples):
    return {
        "train":[s for s in samples if s["sample_date"]<=TRAIN_END and s["target_date"]<=TRAIN_END],
        "validation":[s for s in samples if VAL_START<=s["sample_date"]<=VAL_END and s["target_date"]<=VAL_END],
        "test":[s for s in samples if s["sample_date"]>=TEST_START],
    }

def metrics(actual,pred):
    errors=[p-a for a,p in zip(actual,pred)]
    if not errors: raise ValueError("Empty evaluation split")
    return {"mae_bps":statistics.fmean(abs(e) for e in errors)*10000,
            "rmse_bps":math.sqrt(statistics.fmean(e*e for e in errors))*10000,
            "directional_accuracy_pct":statistics.fmean((a>=0)==(p>=0) for a,p in zip(actual,pred))*100,
            "mean_error_bps":statistics.fmean(errors)*10000}

def label(y):
    return 1 if y>FLAT_BAND else (-1 if y < -FLAT_BAND else 0)

def interval_bounds(price, predicted_return, residual_low, residual_high):
    lower_return = predicted_return + residual_low
    upper_return = max(lower_return, predicted_return + residual_high)
    lower_price = max(0.01, price * (1.0 + lower_return))
    upper_price = max(lower_price, price * (1.0 + upper_return))
    return lower_return, upper_return, lower_price, upper_price

def load_data(data_dir, calendar_path):
    mapping=load_calendar(calendar_path); histories={}; audit={}; excluded=Counter()
    for path in sorted(data_dir.glob("*_daily.csv")):
        symbol=path.name.removesuffix("_daily.csv")
        try:
            raw,a=read_rows(path,mapping)
            if a["invalid"] or a["duplicates"]: excluded["bad_data"]+=1; audit[symbol]=a; continue
            daily=merge_daily_sessions(raw)
            if len(daily)<260: excluded["short_history"]+=1; continue
            histories[symbol]=daily
            audit[symbol]={**a,"daily_bars":len(daily),"first_date":daily[0]["date"],"last_date":daily[-1]["date"]}
        except Exception as e:
            excluded["load_error"]+=1; audit[symbol]={"error":f"{type(e).__name__}: {e}"}
    if len(histories)<10: raise SystemExit(f"Only {len(histories)} instruments passed checks; need at least 10.")
    return histories,{"instruments":len(histories),"excluded":dict(excluded),"audit":audit}

def run(data_dir, calendar_path, out_dir):
    import numpy as np
    from sklearn.dummy import DummyClassifier
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    histories,coverage=load_data(data_dir,calendar_path)
    cal=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(cal.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=cal.get("unmapped_calendar_dates",0)
    reports=[]; forecasts=[]; feature_names=sorted(features(next(iter(histories.values())),20))
    for h in HORIZONS:
        samples=[s for sym,rows in histories.items() for s in make_samples(rows,sym,h)]
        parts=split_samples(samples); tr,va,te=(parts[k] for k in ("train","validation","test"))
        if min(map(len,(tr,va,te)))<100: raise SystemExit(f"H{h}: too few samples train/val/test={len(tr)}/{len(va)}/{len(te)}")
        def mx(part): return np.asarray([[s["x"][k] for k in feature_names] for s in part],dtype=float)
        xt,xv,xe=mx(tr),mx(va),mx(te)
        yt=np.asarray([s["y"] for s in tr]); yv=np.asarray([s["y"] for s in va]); ye=np.asarray([s["y"] for s in te])
        ridge=make_pipeline(StandardScaler(),Ridge(alpha=10.0)).fit(xt,yt)
        boost=HistGradientBoostingRegressor(learning_rate=.05,max_iter=120,max_leaf_nodes=15,l2_regularization=1.0,random_state=42).fit(xt,yt)
        vp={"naive_persistence":np.zeros(len(va)),"ridge":ridge.predict(xv),"hist_gradient_boosting":boost.predict(xv)}
        val_scores={k:metrics(yv.tolist(),v.tolist()) for k,v in vp.items()}
        selected=min(val_scores,key=lambda k:val_scores[k]["mae_bps"])
        tp={"naive_persistence":np.zeros(len(te)),"ridge":ridge.predict(xe),"hist_gradient_boosting":boost.predict(xe)}
        test_scores={k:metrics(ye.tolist(),v.tolist()) for k,v in tp.items()}
        pred=tp[selected]; residual=yv-vp[selected]
        qlo,qhi=np.quantile(residual,[.05,.95]).tolist()
        bounds=[interval_bounds(s["price"],float(pred[i]),float(qlo),float(qhi)) for i,s in enumerate(te)]
        lo=np.asarray([b[0] for b in bounds]); hi=np.asarray([b[1] for b in bounds])
        lower_prices=np.asarray([b[2] for b in bounds]); upper_prices=np.asarray([b[3] for b in bounds])
        train_labels=np.asarray([label(y) for y in yt]); test_labels=np.asarray([label(y) for y in ye])
        clf=(HistGradientBoostingClassifier(learning_rate=.05,max_iter=100,max_leaf_nodes=15,l2_regularization=1.0,random_state=42)
             if len(set(train_labels.tolist()))>1 else DummyClassifier(strategy="prior")).fit(xt,train_labels)
        rawp=clf.predict_proba(xe); cols={int(c):j for j,c in enumerate(clf.classes_)}
        probs={c:(rawp[:,cols[c]] if c in cols else np.zeros(len(te))) for c in (-1,0,1)}
        class_pred=clf.predict(xe)
        brier=statistics.fmean(statistics.fmean((float(probs[c][i])-float(test_labels[i]==c))**2 for c in (-1,0,1)) for i in range(len(te)))
        coverage_pct=statistics.fmean(a<=p<=b for a,p,b in zip(lo,ye,hi))*100
        majority_class=max(set(train_labels.tolist()),key=lambda c:int((train_labels==c).sum()))
        majority_accuracy=statistics.fmean(int(a==majority_class) for a in test_labels)*100
        flat_accuracy=statistics.fmean(int(a==0) for a in test_labels)*100
        for i,s in enumerate(te):
            px=s["price"]; r=float(pred[i])
            forecasts.append({"symbol":s["symbol"],"horizon_sessions":h,"forecast_date":s["sample_date"],"target_date":s["target_date"],
                "current_close":px,"expected_price":px*(1+r),"predicted_return_pct":r*100,
                "lower_90_price":float(lower_prices[i]),"upper_90_price":float(upper_prices[i]),
                "probability_down_pct":float(probs[-1][i])*100,"probability_flat_pct":float(probs[0][i])*100,
                "probability_up_pct":float(probs[1][i])*100,"actual_price":s["actual_price"],
                "actual_return_pct":s["y"]*100,"selected_model":selected})
        reports.append({"horizon_sessions":h,"samples":{"train":len(tr),"validation":len(va),"test":len(te)},
            "train_dates":[min(s["sample_date"] for s in tr),max(s["target_date"] for s in tr)],
            "validation_dates":[min(s["sample_date"] for s in va),max(s["target_date"] for s in va)],
            "test_dates":[min(s["sample_date"] for s in te),max(s["target_date"] for s in te)],
            "validation_comparison":val_scores,"selected_model_by_validation_mae":selected,
            "test_comparison_diagnostic_only":test_scores,
            "direction_classifier":{"accuracy_pct":statistics.fmean(a==b for a,b in zip(test_labels,class_pred))*100,
                "multiclass_brier_score":brier,"flat_band_pct":FLAT_BAND*100,"probabilities_calibrated":False},
            "interval":{"nominal_coverage_pct":90,"observed_test_coverage_pct":coverage_pct,
                "mean_width_pct_of_price":statistics.fmean((b-a)*100 for a,b in zip(lo,hi)),
                "residual_quantiles_from_validation":[float(qlo),float(qhi)]}})
    out_dir.mkdir(parents=True,exist_ok=True)
    report={"run_date":date.today().isoformat(),"module":"Price Prediction Engine v1","read_only":True,
        "live_trading":False,"broker_access":False,"data_source":"existing persisted MOEX daily candle snapshot; no candle download",
        "universe":coverage,"features":feature_names,
        "feature_policy":"lagged OHLC price-action, returns, candle geometry, ranges, volatility and volume ratios; no future data",
        "targets":"close-to-close forward returns after 1, 3, 5 and 10 instrument sessions",
        "models":["naive persistence","Ridge regression","HistGradientBoosting regression","HistGradientBoosting direction classifier"],
        "split_policy":{"train":"sample and target dates <= 2024-12-31","validation":"sample and target dates within 2025",
            "untouched_test":"sample dates from 2026-01-01; targets end within stored history",
            "purging":"exclude samples whose target date crosses a split boundary",
            "selection":"choose regression model using validation MAE only; test never selects a model"},
        "horizons":reports,"limitations":["2026 test is a partial year.","Classifier probabilities are raw and uncalibrated.",
        "90% intervals use validation residual quantiles; realized test coverage can differ.",
        "Pooled model has no ticker identity; instrument-specific behavior may differ.",
        "Bounded universe may have survivorship bias; official calendar mapping is incomplete.",
        "No verified dividends/corporate actions, market impact, taxes, financing or short borrow.",
        "Forecast accuracy does not prove a profitable strategy; trading rules need a separate after-cost backtest.",
        "Research only: no broker credentials or orders."]}
    (out_dir/"price_prediction_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    with (out_dir/"price_prediction_test_forecasts.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(forecasts[0])); w.writeheader(); w.writerows(forecasts)
    print(json.dumps({"instruments":coverage["instruments"],"test_forecasts":len(forecasts),
        "selected_models":{str(x["horizon_sessions"]):x["selected_model_by_validation_mae"] for x in reports}},ensure_ascii=False))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    p.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    p.add_argument("--output-dir",default="reports")
    a=p.parse_args(); run(Path(a.data_dir),Path(a.calendar),Path(a.output_dir)); return 0

if __name__=="__main__": raise SystemExit(main())
