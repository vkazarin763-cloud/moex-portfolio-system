#!/usr/bin/env python3
"""Cost-aware, read-only MOEX daily/hourly LONG/SHORT walk-forward research."""
from __future__ import annotations
import argparse, csv, json, math, statistics
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

HORIZONS = {"1y": 365, "3y": 1095, "5y": 1825}
COST_PER_UNIT = 0.001  # 10 bp per unit of absolute position change
TIMEFRAMES = {"daily": (20, 50), "hourly": (130, 325)}


def load_calendar(path: Path) -> dict[str, str | None]:
    mapping = json.loads(path.read_text(encoding="utf-8")).get("date_mapping")
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("Official MOEX calendar has no date_mapping")
    return mapping


def read_rows(path: Path, mapping: dict[str, str | None]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    if not path.exists():
        return [], {"raw": 0, "invalid": 0, "unmapped": 0, "duplicates": 0}
    with path.open(newline="", encoding="utf-8") as handle:
        raw = list(csv.DictReader(handle))
    parsed, invalid, unmapped, fallback_weekday, skipped_unmapped_weekend = [], 0, 0, 0, 0
    for row in raw:
        try:
            stamp = str(row["begin"]).strip()
            source_day = date.fromisoformat(stamp[:10]).isoformat()
            v = {k: float(row[k]) for k in ("open", "high", "low", "close", "volume")}
            o, h, l, c, volume = (v[k] for k in ("open", "high", "low", "close", "volume"))
            if not stamp or not all(math.isfinite(x) for x in v.values()):
                raise ValueError("non-finite OHLCV")
            if min(o, h, l, c) <= 0 or volume < 0 or l > min(o, c) or h < max(o, c) or l > h:
                raise ValueError("invalid OHLCV")
        except (KeyError, TypeError, ValueError):
            invalid += 1
            continue
        mapped_day = mapping.get(source_day)
        if mapped_day is None:
            unmapped += 1
            # Controlled fallback: retain an unmapped weekday's source date.
            # Weekend-dated candles are excluded because their MOEX session
            # attribution cannot be established without the official calendar.
            if date.fromisoformat(source_day).weekday() >= 5:
                skipped_unmapped_weekend += 1
                continue
            mapped_day = source_day
            fallback_weekday += 1
        parsed.append({"begin": stamp, "date": mapped_day, "open": o,
                       "high": h, "low": l, "close": c, "volume": volume})
    parsed.sort(key=lambda x: x["begin"])
    stamps = [x["begin"] for x in parsed]
    duplicates = len(stamps) - len(set(stamps))
    if duplicates:
        raise ValueError(f"{path.name}: {duplicates} duplicate timestamps; refusing backtest")
    return parsed, {"raw": len(raw), "invalid": invalid, "unmapped": unmapped,
                    "fallback_weekday": fallback_weekday,
                    "skipped_unmapped_weekend": skipped_unmapped_weekend,
                    "duplicates": duplicates}


def merge_daily_sessions(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["date"], []).append(row)
    result = []
    for day, items in sorted(grouped.items()):
        items.sort(key=lambda x: x["begin"])
        result.append({"begin": day, "date": day, "open": items[0]["open"],
                       "high": max(x["high"] for x in items), "low": min(x["low"] for x in items),
                       "close": items[-1]["close"], "volume": sum(x["volume"] for x in items)})
    return result


def sma_signals(rows: list[dict[str, Any]], fast: int, slow: int) -> list[int]:
    closes = [float(x["close"]) for x in rows]
    prefix = [0.0]
    for close in closes:
        prefix.append(prefix[-1] + close)
    signals = [0] * len(closes)
    for i in range(slow - 1, len(closes)):
        fast_avg = (prefix[i + 1] - prefix[i + 1 - fast]) / fast
        slow_avg = (prefix[i + 1] - prefix[i + 1 - slow]) / slow
        signals[i] = 1 if fast_avg > slow_avg else (-1 if fast_avg < slow_avg else 0)
    return signals


def metrics(values: list[float], turnover: float, changes: int, elapsed_years: float) -> dict[str, Any]:
    if not values:
        return {"total_return_pct": None, "cagr_pct": None, "max_drawdown_pct": None,
                "sharpe": None, "volatility_pct": None, "position_changes": 0,
                "turnover_units": 0.0, "observations": 0}
    equity, peak, max_dd = 1.0, 1.0, 0.0
    for value in values:
        equity *= 1.0 + value
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1.0)
    mean = statistics.fmean(values)
    vol = statistics.pstdev(values) if len(values) > 1 else 0.0
    bars_per_year = len(values) / elapsed_years if elapsed_years > 0 else 0.0
    sharpe = mean / vol * math.sqrt(bars_per_year) if vol > 0 and bars_per_year > 0 else None
    cagr = equity ** (1.0 / elapsed_years) - 1.0 if elapsed_years > 0 and equity > 0 else None
    return {"total_return_pct": (equity - 1.0) * 100.0,
            "cagr_pct": cagr * 100.0 if cagr is not None else None,
            "max_drawdown_pct": max_dd * 100.0,
            "sharpe": sharpe,
            "volatility_pct": vol * math.sqrt(bars_per_year) * 100.0 if bars_per_year > 0 else None,
            "position_changes": changes, "turnover_units": turnover, "observations": len(values)}


def walk_forward(rows: list[dict[str, Any]], signals: list[int], direction: str) -> dict[str, Any] | None:
    n = len(rows)
    valid_start, valid_end = max(n // 2, 1), n - 2
    if valid_end - valid_start < 30:
        return None
    edges = [valid_start + (valid_end - valid_start) * i // 3 for i in range(4)]
    values, turnover, changes = [], 0.0, 0
    first_stamp = last_stamp = None
    folds = 0
    for fold in range(3):
        start, end = edges[fold], edges[fold + 1]
        if end - start < 5:
            continue
        previous = 0
        for i in range(start, end):
            raw_signal = signals[i - 1]  # known at previous bar close
            position = raw_signal if direction == "LONG_SHORT" else (
                max(raw_signal, 0) if direction == "LONG" else min(raw_signal, 0))
            change = abs(position - previous)
            bar_return = rows[i + 1]["open"] / rows[i]["open"] - 1.0
            values.append(position * bar_return - COST_PER_UNIT * change)
            turnover += change
            changes += int(change > 0)
            previous = position
            if first_stamp is None:
                first_stamp = rows[i]["begin"]
            last_stamp = rows[i + 1]["begin"]
        folds += 1
    if not values or first_stamp is None or last_stamp is None:
        return None
    start_date, end_date = date.fromisoformat(first_stamp[:10]), date.fromisoformat(last_stamp[:10])
    elapsed = max((end_date - start_date).days / 365.25, 1.0 / 365.25)
    result = metrics(values, turnover, changes, elapsed)
    result.update({"walk_forward_folds": folds, "oos_from": first_stamp, "oos_till": last_stamp})
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="reports/multi_timeframe_candles")
    parser.add_argument("--probe", default="reports/multi_timeframe_data_probe.json")
    parser.add_argument("--calendar", default="reports/moex_stock_calendar.json")
    parser.add_argument("--audit", default="reports/multi_timeframe_data_audit.json")
    parser.add_argument("--output-dir", default="reports")
    args = parser.parse_args()
    data_dir, out = Path(args.data_dir), Path(args.output_dir)
    probe = json.loads(Path(args.probe).read_text(encoding="utf-8"))
    audit = json.loads(Path(args.audit).read_text(encoding="utf-8"))
    calendar_doc = json.loads(Path(args.calendar).read_text(encoding="utf-8"))
    calendar_complete = bool(calendar_doc.get("coverage_complete", False))
    mapping = load_calendar(Path(args.calendar))
    audit_by_symbol = {x["symbol"]: x for x in audit.get("instruments", [])}
    results, exclusions, coverage = [], Counter(), {}
    for instrument in probe.get("instruments", []):
        symbol = instrument["symbol"]
        if audit_by_symbol.get(symbol, {}).get("status") != "ok":
            exclusions["audit_not_ok"] += 1
            continue
        daily_raw, dm = read_rows(data_dir / f"{symbol}_daily.csv", mapping)
        hourly, hm = read_rows(data_dir / f"{symbol}_hourly.csv", mapping)
        if dm["invalid"] or hm["invalid"]:
            exclusions["invalid_ohlcv"] += 1
            continue
        if dm["skipped_unmapped_weekend"] or hm["skipped_unmapped_weekend"]:
            exclusions["unmapped_weekend_rows_skipped"] += (
                dm["skipped_unmapped_weekend"] + hm["skipped_unmapped_weekend"]
            )
        daily = merge_daily_sessions(daily_raw)
        if len(daily) < 100 or len(hourly) < 500:
            exclusions["insufficient_rows"] += 1
            continue
        sessions = Counter(x["date"] for x in hourly)
        sparse = sum(n <= 5 for n in sessions.values())
        coverage[symbol] = {"daily_bars": len(daily), "hourly_bars": len(hourly),
                            "hourly_sessions": len(sessions), "hourly_sessions_1_to_5_bars": sparse,
                            "hourly_sparse_session_ratio_pct": sparse / max(len(sessions), 1) * 100.0,
                            "daily_calendar_unmapped_rows": dm["unmapped"],
                            "hourly_calendar_unmapped_rows": hm["unmapped"],
                            "daily_weekday_source_date_fallbacks": dm["fallback_weekday"],
                            "hourly_weekday_source_date_fallbacks": hm["fallback_weekday"],
                            "daily_unmapped_weekend_rows_skipped": dm["skipped_unmapped_weekend"],
                            "hourly_unmapped_weekend_rows_skipped": hm["skipped_unmapped_weekend"]}
        latest = min(date.fromisoformat(daily[-1]["date"]), date.fromisoformat(hourly[-1]["date"]))
        for timeframe, series in (("daily", daily), ("hourly", hourly)):
            fast, slow = TIMEFRAMES[timeframe]
            all_signals = sma_signals(series, fast, slow)
            for horizon, days in HORIZONS.items():
                cutoff = latest - timedelta(days=days)
                start = next((i for i, x in enumerate(series)
                              if date.fromisoformat(x["date"]) >= cutoff), None)
                if start is None or len(series) - start < slow + 60:
                    exclusions[f"{timeframe}_{horizon}_history_too_short"] += 1
                    continue
                sample, signals = series[start:], all_signals[start:]
                for direction in ("LONG", "SHORT", "LONG_SHORT"):
                    metric = walk_forward(sample, signals, direction)
                    if metric is None:
                        exclusions[f"{timeframe}_{horizon}_too_few_oos_bars"] += 1
                        continue
                    results.append({"symbol": symbol, "timeframe": timeframe, "horizon": horizon,
                                    "direction": direction, "fast_sma_bars": fast, "slow_sma_bars": slow,
                                    "one_way_cost_pct": COST_PER_UNIT * 100.0, **metric})
    expected_instruments = len(probe.get("instruments", []))
    minimum_coverage = max(1, math.ceil(expected_instruments * 0.8))
    if len(coverage) < minimum_coverage:
        raise SystemExit(
            "Refusing to publish strategy conclusions: only "
            f"{len(coverage)}/{expected_instruments} instruments passed data/calendar "
            f"checks; minimum required is {minimum_coverage}."
        )

    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in results:
        groups.setdefault((row["timeframe"], row["horizon"], row["direction"]), []).append(row)
    summary = []
    for (tf, horizon, direction), group in sorted(groups.items()):
        returns = [x["total_return_pct"] for x in group]
        summary.append({"timeframe": tf, "horizon": horizon, "direction": direction,
                        "instruments": len(group), "positive_instruments": sum(x > 0 for x in returns),
                        "mean_return_pct": statistics.fmean(returns),
                        "median_return_pct": statistics.median(returns),
                        "median_max_drawdown_pct": statistics.median(x["max_drawdown_pct"] for x in group),
                        "median_cagr_pct": statistics.median(x["cagr_pct"] for x in group if x["cagr_pct"] is not None),
                        "median_sharpe": statistics.median(x["sharpe"] for x in group if x["sharpe"] is not None),
                        "median_position_changes": statistics.median(x["position_changes"] for x in group)})
    report = {"run_date": date.today().isoformat(),
              "source": "stored MOEX ISS candles + partially available official MOEX stock calendar",
              "calendar_coverage_complete": calendar_complete,
              "calendar_unmapped_dates": calendar_doc.get("unmapped_calendar_dates", 0),
              "calendar_fallback_policy": (
                  "Mapped dates use official MOEX session mapping; unmapped weekdays retain "
                  "their source date and are explicitly counted; unmapped weekend-dated candles "
                  "are excluded. Results are provisional and must not be treated as fully "
                  "session-normalized until the historical calendar is complete."
              ),
              "read_only": True, "live_trading": False, "broker_access": False,
              "strategy": "SMA trend direction; daily 20/50 and hourly 130/325 bars",
              "signal_timing": "prior bar close signal; enter at next bar open; hold open-to-open",
              "cost_model": {"one_way_cost_per_position_unit": COST_PER_UNIT,
                             "note": "10 bp per unit of absolute position change; LONG-to-SHORT flip costs 20 bp"},
              "walk_forward": "first half warm-up; second half split into three sequential OOS folds; fixed parameters",
              "horizons_calendar_days": HORIZONS, "instrument_coverage": coverage,
              "exclusions": dict(exclusions), "summary": summary, "instrument_results": results,
              "limitations": [
                  "Independent instrument tests, not a portfolio-level simulation.",
                  "Hourly periods approximate 20/50 sessions at 6.5 bars per session; real schedules and sparse sessions vary.",
                  "Corporate-action/dividend adjustments are not independently verified.",
                  "Borrow, short-sale restrictions, market impact and instrument-specific fees are not modeled.",
                  "Annualized hourly metrics use observed OOS bar frequency; irregular series require caution.",
                  "Bounded M1-eligible sample, not the full MOEX universe.",
                  "Weekly/monthly variants deferred pending separate validation."
              ]}
    out.mkdir(parents=True, exist_ok=True)
    (out / "multi_timeframe_strategy_research.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = list(results[0]) if results else ["symbol", "timeframe", "horizon", "direction"]
    with (out / "multi_timeframe_strategy_research.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader(); writer.writerows(results)
    fields = list(summary[0]) if summary else ["timeframe", "horizon", "direction"]
    with (out / "multi_timeframe_strategy_summary.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader(); writer.writerows(summary)
    print(json.dumps({"summary_rows": len(summary), "instrument_rows": len(results),
                      "instruments": len(coverage), "exclusions": dict(exclusions)}, ensure_ascii=False))
    if not results:
        raise SystemExit("No eligible walk-forward results; inspect calendar and data-quality reports.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
