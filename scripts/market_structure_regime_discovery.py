#!/usr/bin/env python3
"""Market-structure and volatility-regime pattern discovery; research only. Experiment v1."""
from __future__ import annotations
import argparse, json, statistics
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.price_prediction_engine import HORIZONS, load_data, make_samples, split_samples
    from scripts.market_pattern_discovery import stats
except ModuleNotFoundError:
    from price_prediction_engine import HORIZONS, load_data, make_samples, split_samples
    from market_pattern_discovery import stats

STRUCTURE_FEATURES = (
    "breakout_up_20", "breakout_down_20", "false_break_up_20",
    "false_break_down_20", "trend_efficiency_10", "range_expansion",
    "volatility_regime", "volume_price_agreement",
)

def structure_features(rows: list[dict[str, Any]], i: int) -> dict[str, float]:
    bar = rows[i]
    close, prev = float(bar["close"]), float(rows[i-1]["close"])
    prior_high = max(float(r["high"]) for r in rows[i-20:i])
    prior_low = min(float(r["low"]) for r in rows[i-20:i])
    span = max(float(bar["high"]) - float(bar["low"]), 1e-12)
    daily_returns = [float(rows[j]["close"])/float(rows[j-1]["close"])-1 for j in range(i-9, i+1)]
    vol5 = statistics.pstdev(daily_returns[-5:])
    vol20 = statistics.pstdev([
        float(rows[j]["close"])/float(rows[j-1]["close"])-1 for j in range(i-19, i+1)
    ])
    prior_ranges = [
        (float(rows[j]["high"])-float(rows[j]["low"]))/float(rows[j-1]["close"])
        for j in range(i-20, i)
    ]
    mean_range = statistics.fmean(prior_ranges)
    abs_path = sum(abs(x) for x in daily_returns)
    net_move = close/float(rows[i-10]["close"])-1
    volume = max(float(bar.get("volume", 0)), 0.0)
    prior_volumes = [max(float(rows[j].get("volume", 0)), 0.0) for j in range(i-20, i)]
    median_volume = statistics.median(prior_volumes)
    volume_surprise = volume/median_volume-1 if median_volume > 0 else 0.0
    return {
        "breakout_up_20": close/prior_high-1,
        "breakout_down_20": close/prior_low-1,
        "false_break_up_20": 1.0 if float(bar["high"]) > prior_high and close < prior_high else 0.0,
        "false_break_down_20": 1.0 if float(bar["low"]) < prior_low and close > prior_low else 0.0,
        "trend_efficiency_10": min(1.0, abs(net_move)/abs_path) if abs_path > 1e-12 else 0.0,
        "range_expansion": (span/prev)/mean_range if mean_range > 1e-12 else 0.0,
        "volatility_regime": vol5/vol20 if vol20 > 1e-12 else 1.0,
        "volume_price_agreement": (1.0 if close >= prev else -1.0) * (1.0 if volume_surprise >= 0 else -1.0),
    }

def enrich_samples(histories, horizon):
    result = []
    for symbol, rows in histories.items():
        by_date = {r["date"]: i for i, r in enumerate(rows)}
        for sample in make_samples(rows, symbol, horizon):
            sample["x"].update(structure_features(rows, by_date[sample["sample_date"]]))
            result.append(sample)
    return result

def quantile(values, q):
    return float(statistics.quantiles(values, n=100, method="inclusive")[q-1])

def build_candidates(train):
    thresholds = {}
    for feature in STRUCTURE_FEATURES:
        values = [float(s["x"][feature]) for s in train]
        thresholds[feature] = {"low": quantile(values, 25), "high": quantile(values, 75)}
    candidates = []
    # Explicit event definitions, not optimized indicator combinations.
    for feature in ("false_break_up_20", "false_break_down_20"):
        candidates.append({"conditions": [(feature, "high", 0.5)], "description": feature + " event"})
    for feature in ("breakout_up_20", "breakout_down_20", "trend_efficiency_10",
                    "range_expansion", "volatility_regime", "volume_price_agreement"):
        for side in ("low", "high"):
            candidates.append({"conditions": [(feature, side, thresholds[feature][side])],
                               "description": f"{feature} {side} q25/q75"})
    # Pair interactions across distinct structural families.
    pair_specs = (
        ("false_break_up_20", "trend_efficiency_10"),
        ("false_break_down_20", "trend_efficiency_10"),
        ("breakout_up_20", "volume_price_agreement"),
        ("breakout_down_20", "volume_price_agreement"),
        ("range_expansion", "volatility_regime"),
        ("trend_efficiency_10", "volatility_regime"),
    )
    for left, right in pair_specs:
        for a in ("low", "high"):
            for b in ("low", "high"):
                ta = 0.5 if left.startswith("false_break") and a == "high" else thresholds[left][a]
                tb = thresholds[right][b]
                candidates.append({"conditions": [(left, a, ta), (right, b, tb)],
                                   "description": f"{left} {a} AND {right} {b}"})
    return candidates

def matches(sample, candidate):
    for feature, side, threshold in candidate["conditions"]:
        value = float(sample["x"][feature])
        if side == "high" and value < threshold: return False
        if side == "low" and value > threshold: return False
    return True

def evaluate(train, validation, test):
    ranked = []
    for candidate in build_candidates(train):
        tr = [s for s in train if matches(s, candidate)]
        va = [s for s in validation if matches(s, candidate)]
        if len(tr) < 80 or len(va) < 30: continue
        direction = 1 if statistics.fmean(float(s["y"]) for s in tr) >= 0 else -1
        test_matches = [s for s in test if matches(s, candidate)]
        test_by_symbol = {}
        for symbol in sorted({s["symbol"] for s in test_matches}):
            symbol_samples = [s for s in test_matches if s["symbol"] == symbol]
            test_by_symbol[symbol] = stats(symbol_samples, direction, 30)
        sufficiently_sampled = [v for v in test_by_symbol.values() if v["n"] >= 10]
        ranked.append({
            "pattern": candidate["description"],
            "conditions": candidate["conditions"],
            "direction": "LONG" if direction == 1 else "SHORT",
            "train": stats(tr, direction, 10),
            "validation": {str(c): stats(va, direction, c) for c in (10,20,30)},
            "test_diagnostic_only": {str(c): stats(test_matches, direction, c)
                                     for c in (10,20,30)},
            "test_symbol_stability_at_30bps": {
                "instruments_with_any_test_events": len(test_by_symbol),
                "instruments_with_at_least_10_events": len(sufficiently_sampled),
                "positive_instruments_at_least_10_events": sum(
                    v["mean_net_bps"] > 0 for v in sufficiently_sampled),
                "per_instrument": test_by_symbol,
            },
        })
    ranked.sort(key=lambda x: (x["validation"]["30"]["mean_net_bps"],
                               x["validation"]["30"]["n"]), reverse=True)
    return ranked

def run(data_dir: Path, calendar_path: Path, out_dir: Path):
    histories, coverage = load_data(data_dir, calendar_path)
    reports=[]
    for horizon in HORIZONS:
        parts=split_samples(enrich_samples(histories,horizon))
        ranked=evaluate(parts["train"],parts["validation"],parts["test"])
        reports.append({"horizon_sessions":horizon,
                        "sample_counts":{k:len(parts[k]) for k in ("train","validation","test")},
                        "candidate_count_after_sample_filter":len(ranked),
                        "top_validation_patterns":ranked[:20],
                        "test_is_diagnostic_only":True})
    calendar=json.loads(calendar_path.read_text(encoding="utf-8"))
    coverage["calendar_coverage_complete"]=bool(calendar.get("coverage_complete",False))
    coverage["unmapped_calendar_dates"]=calendar.get("unmapped_calendar_dates",0)
    report={
        "run_date":date.today().isoformat(),
        "module":"Market Structure and Regime Discovery v1",
        "experiment_id":"market-structure-regime-v1",
        "read_only":True,"live_trading":False,"broker_access":False,
        "data_source":"existing persisted MOEX daily candle snapshot; no candle download",
        "universe":coverage,
        "features":list(STRUCTURE_FEATURES),
        "method":"Train-only q25/q75 thresholds and explicit false-breakout events; direction fixed by train mean; rank by validation net expectancy at 30 bps; test diagnostics are never used for selection.",
        "split_policy":{"train":"sample and target dates <= 2024-12-31",
                        "validation":"sample and target dates within 2025",
                        "test":"sample dates from 2026-01-01; test not used for selection",
                        "purging":"inherited chronological split with target-boundary purging"},
        "cost_stress_round_trip_bps":[10,20,30],
        "horizons":reports,
        "limitations":[
            "This is a new candidate family, not a validated strategy; broad candidate search creates multiple-testing risk.",
            "Test values are diagnostic only and do not establish repeated out-of-sample stability.",
            "Forward event returns overlap and are not portfolio returns or CAGR.",
            "Flat costs are assumptions; actual fees, spread, slippage, financing, taxes and short borrow are not verified.",
            "Calendar mapping is incomplete and survivorship bias may remain; 2026 is partial.",
            "Equities only; no futures. Research only; no broker or live orders."
        ]}
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/"market_structure_regime_report.json").write_text(
        json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({"instruments":coverage["instruments"],
        "top_patterns":{str(r["horizon_sessions"]):[
            {"pattern":p["pattern"],"direction":p["direction"],
             "validation_30bps":round(p["validation"]["30"]["mean_net_bps"],2),
             "test_30bps":round(p["test_diagnostic_only"]["30"].get("mean_net_bps",0),2),
             "test_n":p["test_diagnostic_only"]["30"].get("n",0)}
            for p in r["top_validation_patterns"][:5]] for r in reports}},ensure_ascii=False))
    return report

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--data-dir",default="reports/multi_timeframe_candles")
    parser.add_argument("--calendar",default="reports/moex_stock_calendar.json")
    parser.add_argument("--output-dir",default="reports")
    args=parser.parse_args()
    run(Path(args.data_dir),Path(args.calendar),Path(args.output_dir))

if __name__=="__main__": main()
