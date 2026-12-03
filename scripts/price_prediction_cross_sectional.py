#!/usr/bin/env python3
"""Cross-sectional price prediction research using only information known at each close."""
from __future__ import annotations
import argparse, json, math, statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.price_prediction_engine import HORIZONS, load_data, make_samples, split_samples, metrics
except ModuleNotFoundError:
    from price_prediction_engine import HORIZONS, load_data, make_samples, split_samples, metrics

CS_INPUTS = ("return_1", "return_5", "return_20")

def percentile_rank(value: float, values: list[float]) -> float:
    if not values:
        return 0.5
    less = sum(v < value for v in values)
    equal = sum(v == value for v in values)
    return (less + 0.5 * equal) / len(values)

def add_cross_sectional_features(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add same-date cross-sectional ranks and market breadth; never uses future targets."""
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sample in samples:
        by_date[sample["sample_date"]].append(sample)
    enriched = []
    for day, group in by_date.items():
        vectors = {key: [float(s["x"][key]) for s in group] for key in CS_INPUTS}
        market = {}
        for key, vals in vectors.items():
            market[key] = {
                "median": statistics.median(vals),
                "mean": statistics.fmean(vals),
                "dispersion": statistics.pstdev(vals) if len(vals) > 1 else 0.0,
                "breadth_positive": sum(v > 0 for v in vals) / len(vals),
                "breadth_negative": sum(v < 0 for v in vals) / len(vals),
            }
        for sample in group:
            x = dict(sample["x"])
            for key, vals in vectors.items():
                suffix = key.removeprefix("return_")
                x[f"cs_rank_return_{suffix}"] = percentile_rank(float(sample["x"][key]), vals)
                x[f"market_median_return_{suffix}"] = market[key]["median"]
                x[f"market_mean_return_{suffix}"] = market[key]["mean"]
                x[f"market_dispersion_return_{suffix}"] = market[key]["dispersion"]
                x[f"market_breadth_positive_{suffix}"] = market[key]["breadth_positive"]
                x[f"market_breadth_negative_{suffix}"] = market[key]["breadth_negative"]
            x["cross_section_instruments"] = float(len(group))
            enriched.append({**sample, "x": x})
    return enriched

def fit_and_score(train, validation, test, feature_names):
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    def matrix(part):
        return np.asarray([[s["x"][k] for k in feature_names] for s in part], dtype=float)
    xt, xv, xe = matrix(train), matrix(validation), matrix(test)
    yt = np.asarray([s["y"] for s in train])
    yv = np.asarray([s["y"] for s in validation])
    ye = np.asarray([s["y"] for s in test])
    models = {
        "ridge": make_pipeline(StandardScaler(), Ridge(alpha=10.0)),
        "hist_gradient_boosting": HistGradientBoostingRegressor(
            learning_rate=.05, max_iter=120, max_leaf_nodes=15,
            l2_regularization=1.0, random_state=42),
    }
    out = {"naive_persistence": {
        "validation": metrics(yv.tolist(), np.zeros(len(yv)).tolist()),
        "test": metrics(ye.tolist(), np.zeros(len(ye)).tolist())}}
    for name, model in models.items():
        model.fit(xt, yt)
        pv, pe = model.predict(xv), model.predict(xe)
        out[name] = {
            "validation": metrics(yv.tolist(), pv.tolist()),
            "test": metrics(ye.tolist(), pe.tolist()),
        }
    return out

def run(data_dir: Path, calendar_path: Path, out_dir: Path):
    histories, coverage = load_data(data_dir, calendar_path)
    reports = []
    for horizon in HORIZONS:
        raw = [sample for symbol, rows in histories.items()
               for sample in make_samples(rows, symbol, horizon)]
        enriched = add_cross_sectional_features(raw)
        parts = split_samples(enriched)
        train, validation, test = (parts[k] for k in ("train", "validation", "test"))
        if min(map(len, (train, validation, test))) < 100:
            raise SystemExit(f"H{horizon}: too few samples {len(train)}/{len(validation)}/{len(test)}")
        base_features = sorted(train[0]["x"].keys() - set(k for k in train[0]["x"] if k.startswith(("cs_", "market_", "cross_section_"))))
        all_features = sorted(enriched[0]["x"].keys())
        base_scores = fit_and_score(train, validation, test, base_features)
        cross_scores = fit_and_score(train, validation, test, all_features)
        comparison = {"naive_persistence": base_scores["naive_persistence"]}
        for model in ("ridge", "hist_gradient_boosting"):
            comparison[f"base_{model}"] = base_scores[model]
            comparison[f"cross_sectional_{model}"] = cross_scores[model]
        selected = min(comparison, key=lambda k: comparison[k]["validation"]["mae_bps"])
        reports.append({
            "horizon_sessions": horizon,
            "samples": {"train": len(train), "validation": len(validation), "test": len(test)},
            "selected_by_validation_mae": selected,
            "comparison": comparison,
            "feature_groups": {
                "base_price_action": len(base_features),
                "cross_sectional_market_context": len(all_features) - len(base_features),
            },
            "test_is_diagnostic_only": True,
        })
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "run_date": date.today().isoformat(),
        "module": "Price Prediction Engine v2 — cross-sectional context",
        "read_only": True, "live_trading": False, "broker_access": False,
        "data_source": "existing persisted MOEX daily candle snapshot; no candle download",
        "universe": coverage,
        "feature_policy": (
            "Base lagged OHLC features plus same-date cross-sectional return ranks, "
            "equal-weight market median/mean returns, breadth and dispersion. "
            "All cross-sectional values use only instruments' data available at the forecast close."
        ),
        "split_policy": {
            "train": "sample and target dates <= 2024-12-31",
            "validation": "sample and target dates within 2025",
            "untouched_test": "sample dates from 2026-01-01; targets end within stored history",
            "purging": "exclude samples whose target date crosses a split boundary",
            "selection": "select feature/model variant using validation MAE only; test never selects a model",
        },
        "horizons": reports,
        "limitations": [
            "2026 test is a partial year; cross-sectional universe coverage varies by date.",
            "The pooled universe can contain survivorship bias and is not a full MOEX market index.",
            "Official session mapping is incomplete.",
            "No verified dividends/corporate actions, market impact, taxes, financing or short borrow.",
            "A lower forecast error does not prove a profitable trading strategy.",
            "Research only; no broker connection or orders.",
        ],
    }
    (out_dir / "price_prediction_cross_sectional_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({
        "instruments": coverage["instruments"],
        "selected_models": {str(r["horizon_sessions"]): r["selected_by_validation_mae"] for r in reports},
    }, ensure_ascii=False))
    return report

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="reports/multi_timeframe_candles")
    parser.add_argument("--calendar", default="reports/moex_stock_calendar.json")
    parser.add_argument("--output-dir", default="reports")
    args = parser.parse_args()
    run(Path(args.data_dir), Path(args.calendar), Path(args.output_dir))

if __name__ == "__main__":
    main()
