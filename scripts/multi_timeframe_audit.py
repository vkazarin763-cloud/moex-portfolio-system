#!/usr/bin/env python3
"""Audit exported MOEX hourly/daily candles and derive complete weekly/monthly bars.

Research-only: reads local CircleCI artifacts, never connects to a broker.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.multi_timeframe_bars import aggregate_daily_bars
except ModuleNotFoundError:
    from multi_timeframe_bars import aggregate_daily_bars


FIELDS = ("begin", "open", "high", "low", "close", "volume")


def read_candles(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not path.exists():
        return [], {"file_exists": False, "raw_count": 0, "valid_count": 0,
                    "invalid_rows": 0, "duplicate_timestamps": 0}
    raw_rows: list[dict[str, Any]] = []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not set(FIELDS).issubset(reader.fieldnames):
            raise ValueError(f"{path}: missing required CSV columns")
        raw_rows = list(reader)

    valid: list[dict[str, Any]] = []
    invalid = 0
    for row in raw_rows:
        try:
            stamp = str(row["begin"]).strip()
            day = date.fromisoformat(stamp[:10])
            opening, high, low, close, volume = (
                float(row[key]) for key in ("open", "high", "low", "close", "volume")
            )
            values = (opening, high, low, close, volume)
            if not stamp or any(not math.isfinite(value) for value in values):
                raise ValueError("non-finite OHLCV")
            if min(opening, high, low, close) <= 0 or volume < 0:
                raise ValueError("non-positive price or negative volume")
            if low > min(opening, close) or high < max(opening, close) or low > high:
                raise ValueError("invalid OHLC range")
            valid.append({
                "begin": stamp, "date": day.isoformat(),
                "open": opening, "high": high, "low": low,
                "close": close, "volume": volume,
            })
        except (KeyError, TypeError, ValueError):
            invalid += 1

    valid.sort(key=lambda item: item["begin"])
    stamps = [item["begin"] for item in valid]
    duplicates = len(stamps) - len(set(stamps))
    return valid, {
        "file_exists": True,
        "raw_count": len(raw_rows),
        "valid_count": len(valid),
        "invalid_rows": invalid,
        "duplicate_timestamps": duplicates,
        "first_candle": stamps[0] if stamps else None,
        "last_candle": stamps[-1] if stamps else None,
        "weekend_candle_count": sum(
            date.fromisoformat(item["date"]).weekday() >= 5 for item in valid
        ),
    }


def _daily_gaps(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    gaps = []
    for previous, current in zip(rows, rows[1:]):
        left = date.fromisoformat(previous["date"])
        right = date.fromisoformat(current["date"])
        days = (right - left).days
        if days > 10:
            gaps.append({"previous_date": left.isoformat(),
                         "next_date": right.isoformat(),
                         "calendar_days": days})
    return gaps


def _write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["period", "period_start", "period_end", "open", "high",
              "low", "close", "volume", "observed_daily_sessions", "source"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _apply_session_mapping(
    rows: list[dict[str, Any]], mapping: dict[str, str | None],
    require_complete_mapping: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    mapped_rows = []
    remapped = 0
    for row in rows:
        if require_complete_mapping and row["date"] not in mapping:
            raise ValueError(
                f"MOEX calendar does not cover candle date {row['date']}"
            )
        target = mapping.get(row["date"], row["date"])
        if target is None:
            if require_complete_mapping:
                raise ValueError(
                    f"MOEX calendar has no trading-session attribution for candle date {row['date']}"
                )
            # Without a supplied calendar, retain the original date for a provisional audit.
            target = row["date"]
        if target != row["date"]:
            remapped += 1
        mapped_rows.append({
            **row,
            "source_date": row["date"],
            "date": target,
            "calendar_session_date": target,
        })
    return mapped_rows, remapped


def _merge_daily_session_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["date"], []).append(row)
    merged = []
    for session_date, items in sorted(grouped.items()):
        items.sort(key=lambda item: item["begin"])
        merged.append({
            **items[-1],
            "date": session_date,
            "begin": items[0]["begin"],
            "open": items[0]["open"],
            "high": max(item["high"] for item in items),
            "low": min(item["low"] for item in items),
            "close": items[-1]["close"],
            "volume": sum(item["volume"] for item in items),
            "source_rows_merged": len(items),
            "source_dates": [item.get("source_date", item["date"]) for item in items],
            "source_begins": [item["begin"] for item in items],
        })
    return merged


def audit_symbol(
    symbol: str, data_dir: Path, start: str, end: str,
    session_mapping: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    hourly, hourly_meta = read_candles(data_dir / f"{symbol}_hourly.csv")
    daily, daily_meta = read_candles(data_dir / f"{symbol}_daily.csv")
    session_mapping = session_mapping or {}
    # Preserve dates absent from the published historical calendar unchanged,
    # and count them instead of inventing an exchange-session attribution.
    hourly_unmapped = sum(1 for row in hourly
        if row["date"] not in session_mapping or session_mapping.get(row["date"]) is None)
    daily_unmapped = sum(1 for row in daily
        if row["date"] not in session_mapping or session_mapping.get(row["date"]) is None)
    hourly, hourly_remapped = _apply_session_mapping(hourly, session_mapping)
    daily, daily_remapped = _apply_session_mapping(daily, session_mapping)
    daily = _merge_daily_session_rows(daily)

    daily_dates = {row["date"] for row in daily}
    hourly_counts = Counter(row["date"] for row in hourly)
    hourly_dates = set(hourly_counts)
    missing_hourly_dates = sorted(daily_dates - hourly_dates)
    per_day = sorted(hourly_counts.values())

    weekly: list[dict[str, Any]] = []
    monthly: list[dict[str, Any]] = []
    aggregation_error = None
    if daily_meta["file_exists"] and daily_meta["invalid_rows"] == 0 and daily_meta["duplicate_timestamps"] == 0:
        try:
            # Exclude partial calendar periods at both ends of the requested range.
            for timeframe, target in (("weekly", weekly), ("monthly", monthly)):
                derived = aggregate_daily_bars(
                    daily, timeframe, as_of=end, exclude_incomplete=True
                )
                target.extend(
                    row for row in derived
                    if row["period_start"] >= start and row["period_end"] <= end
                )
        except (ValueError, KeyError) as exc:
            aggregation_error = f"{type(exc).__name__}: {exc}"

    metadata_match = {
        "hourly_count": hourly_meta.get("valid_count") == _metadata_count(symbol, "hourly"),
        "daily_count": daily_meta.get("valid_count") == _metadata_count(symbol, "daily"),
    }
    status = "ok"
    if not hourly_meta["file_exists"] or not daily_meta["file_exists"]:
        status = "missing_csv"
    elif hourly_meta["invalid_rows"] or daily_meta["invalid_rows"]:
        status = "invalid_ohlcv"
    elif hourly_meta["duplicate_timestamps"] or daily_meta["duplicate_timestamps"]:
        status = "duplicate_timestamps"
    elif missing_hourly_dates:
        status = "missing_hourly_session"
    elif aggregation_error:
        status = "aggregation_error"
    elif not all(metadata_match.values()):
        status = "metadata_count_mismatch"

    return {
        "symbol": symbol,
        "status": status,
        "hourly": hourly_meta,
        "daily": daily_meta,
        "hourly_daily_alignment": {
            "daily_sessions": len(daily_dates),
            "hourly_observed_sessions": len(hourly_dates),
            "daily_sessions_without_hourly_candle_count": len(missing_hourly_dates),
            "daily_sessions_without_hourly_candles": missing_hourly_dates,
            "hourly_candles_per_observed_date_min": min(per_day) if per_day else 0,
            "hourly_candles_per_observed_date_median": (
                statistics.median(per_day) if per_day else 0
            ),
            "hourly_candles_per_observed_date_max": max(per_day) if per_day else 0,
            "sessions_with_1_to_5_hourly_candles": sum(n <= 5 for n in per_day),
            "sessions_with_6_to_9_hourly_candles": sum(6 <= n <= 9 for n in per_day),
            "sessions_with_10_to_14_hourly_candles": sum(10 <= n <= 14 for n in per_day),
            "sessions_with_15_or_more_hourly_candles": sum(n >= 15 for n in per_day),
            "note": "A date with one hourly candle is counted as observed, not as a complete intraday session.",
        },
        "daily_gaps_over_10_calendar_days": _daily_gaps(daily),
        "calendar_session_mapping": {
            "hourly_candles_remapped": hourly_remapped,
            "daily_candles_remapped": daily_remapped,
            "daily_rows_after_session_merge": len(daily),
            "hourly_candles_without_official_calendar_mapping": hourly_unmapped,
            "daily_candles_without_official_calendar_mapping": daily_unmapped,
            "mapping_applied": bool(session_mapping),
        },
        "weekly_derived_bars": len(weekly),
        "monthly_derived_bars": len(monthly),
        "metadata_count_match": metadata_match,
        "aggregation_error": aggregation_error,
        "_weekly_rows": weekly,
        "_monthly_rows": monthly,
    }


def _metadata_count(symbol: str, timeframe: str) -> int | None:
    report = _REPORT_CACHE
    for row in report.get("instruments", []):
        if row.get("symbol") == symbol:
            sample = row.get(f"{timeframe}_sample") or {}
            value = sample.get("valid_candle_count")
            return int(value) if value is not None else None
    return None


_REPORT_CACHE: dict[str, Any] = {}


def run_audit(report_path: Path, data_dir: Path, output_dir: Path) -> dict[str, Any]:
    global _REPORT_CACHE
    _REPORT_CACHE = json.loads(report_path.read_text(encoding="utf-8"))
    calendar_path = output_dir / "moex_stock_calendar.json"
    if not calendar_path.exists():
        raise FileNotFoundError(
            f"Official MOEX calendar is required before audit: {calendar_path}"
        )
    calendar_report = json.loads(calendar_path.read_text(encoding="utf-8"))
    session_mapping = calendar_report.get("date_mapping")
    if not isinstance(session_mapping, dict):
        raise ValueError("MOEX calendar has no date_mapping; refusing session normalization")
    window = _REPORT_CACHE["requested_window"]
    start, end = window["from"], window["till"]
    rows = []
    output_dir.mkdir(parents=True, exist_ok=True)
    for instrument in _REPORT_CACHE.get("instruments", []):
        symbol = instrument["symbol"]
        result = audit_symbol(symbol, data_dir, start, end, session_mapping)
        _write_rows(data_dir / f"{symbol}_weekly.csv", result.pop("_weekly_rows"))
        _write_rows(data_dir / f"{symbol}_monthly.csv", result.pop("_monthly_rows"))
        rows.append(result)

    summary = {
        "instrument_count": len(rows),
        "status_ok": sum(row["status"] == "ok" for row in rows),
        "status_not_ok": sum(row["status"] != "ok" for row in rows),
        "daily_valid_candles": sum(row["daily"]["valid_count"] for row in rows),
        "hourly_valid_candles": sum(row["hourly"]["valid_count"] for row in rows),
        "daily_invalid_rows": sum(row["daily"]["invalid_rows"] for row in rows),
        "hourly_invalid_rows": sum(row["hourly"]["invalid_rows"] for row in rows),
        "daily_duplicate_timestamps": sum(row["daily"]["duplicate_timestamps"] for row in rows),
        "hourly_duplicate_timestamps": sum(row["hourly"]["duplicate_timestamps"] for row in rows),
        "daily_weekend_candles": sum(row["daily"].get("weekend_candle_count", 0) for row in rows),
        "hourly_weekend_candles": sum(row["hourly"].get("weekend_candle_count", 0) for row in rows),
        "daily_candles_without_official_calendar_mapping": sum(
            row["calendar_session_mapping"]["daily_candles_without_official_calendar_mapping"] for row in rows
        ),
        "hourly_candles_without_official_calendar_mapping": sum(
            row["calendar_session_mapping"]["hourly_candles_without_official_calendar_mapping"] for row in rows
        ),
        "daily_sessions_without_hourly_candles": sum(
            row["hourly_daily_alignment"]["daily_sessions_without_hourly_candle_count"] for row in rows
        ),
        "weekly_derived_bars": sum(row["weekly_derived_bars"] for row in rows),
        "monthly_derived_bars": sum(row["monthly_derived_bars"] for row in rows),
        "metadata_count_mismatches": sum(not all(row["metadata_count_match"].values()) for row in rows),
        "instruments_with_sessions_of_1_to_5_hourly_candles": sum(
            row["hourly_daily_alignment"]["sessions_with_1_to_5_hourly_candles"] > 0 for row in rows
        ),
    }
    report = {
        "run_date": _REPORT_CACHE.get("run_date"),
        "source": _REPORT_CACHE.get("source"),
        "requested_window": window,
        "selection": _REPORT_CACHE.get("selection"),
        "read_only": True,
        "execution_enabled": False,
        "weekly_monthly_ready_for_backtest": False,
        "weekend_session_attribution_verified": (
            summary["daily_candles_without_official_calendar_mapping"] == 0
            and summary["hourly_candles_without_official_calendar_mapping"] == 0
        ),
        "calendar_source": calendar_report.get("source"),
        "calendar_session_mapping_rule": calendar_report.get("additional_session_mapping_rule"),
        "method": {
            "weekly_monthly": "Derived from validated daily candles using calendar periods; partial periods crossing either requested-window boundary are excluded.",
            "hourly_completeness": "Reports observed hourly candles per actual daily session; it does not assume every clock hour must trade.",
            "weekends": "Weekend-dated hourly and daily candles are assigned to the official next regular trading date from the MOEX calendar; daily rows landing on the same session date are merged in timestamp order.",
            "weekly_monthly_readiness": "CALENDAR_NORMALIZED: weekly/monthly bars are derived from daily ISS candles after official MOEX additional-session attribution. Data quality and completeness checks still apply; this alone is not evidence of strategy profitability.",
        },
        "summary": summary,
        "limitations": [
            "M1 sample is bounded, not the full MOEX share universe.",
            "Corporate-action and dividend adjustments are not verified.",
            "Hourly candle count is a first-pass liquidity/completeness proxy, not an exchange-session schedule validation.",
            "Calendar normalization assigns additional sessions using official MOEX records where published; candles outside official calendar coverage retain original dates and are counted as unattributed. Do not treat those dates as exchange-session normalized.",
            "This audit does not calculate strategy returns or simulate orders.",
        ],
        "instruments": rows,
    }
    (output_dir / "multi_timeframe_data_audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    fields = [
        "symbol", "status", "daily_valid", "hourly_valid", "daily_weekend",
        "hourly_weekend", "daily_missing_hourly", "hourly_min_per_day",
        "hourly_median_per_day", "hourly_max_per_day", "weekly_bars",
        "monthly_bars", "metadata_counts_match",
    ]
    with (output_dir / "multi_timeframe_data_audit.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            align = row["hourly_daily_alignment"]
            writer.writerow({
                "symbol": row["symbol"], "status": row["status"],
                "daily_valid": row["daily"]["valid_count"],
                "hourly_valid": row["hourly"]["valid_count"],
                "daily_weekend": row["daily"].get("weekend_candle_count", 0),
                "hourly_weekend": row["hourly"].get("weekend_candle_count", 0),
                "daily_missing_hourly": align["daily_sessions_without_hourly_candle_count"],
                "hourly_min_per_day": align["hourly_candles_per_observed_date_min"],
                "hourly_median_per_day": align["hourly_candles_per_observed_date_median"],
                "hourly_max_per_day": align["hourly_candles_per_observed_date_max"],
                "weekly_bars": row["weekly_derived_bars"],
                "monthly_bars": row["monthly_derived_bars"],
                "metadata_counts_match": all(row["metadata_count_match"].values()),
            })
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", default="reports/multi_timeframe_data_probe.json")
    parser.add_argument("--data-dir", default="reports/multi_timeframe_candles")
    parser.add_argument("--output-dir", default="reports")
    args = parser.parse_args()
    report = run_audit(Path(args.report), Path(args.data_dir), Path(args.output_dir))
    print("MULTI-TIMEFRAME DATA AUDIT:", json.dumps(report["summary"], ensure_ascii=False))
    return 0 if report["summary"]["status_not_ok"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
