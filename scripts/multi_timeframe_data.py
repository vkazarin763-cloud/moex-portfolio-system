#!/usr/bin/env python3
"""Read-only MOEX ISS multi-timeframe data probe; no trading or broker access."""
from __future__ import annotations

import argparse
import csv
import json
import math
import ssl
import time
try:
    from scripts.moex_iss_tls import create_iss_ssl_context
except ModuleNotFoundError:  # direct execution: python scripts/multi_timeframe_data.py
    from moex_iss_tls import create_iss_ssl_context
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any

BASE = "https://iss.moex.com/iss"
INTERVALS = {"hourly": 60, "daily": 24, "weekly": 7, "monthly": 31}
PAGE_SIZE = 500
MAX_PAGES = 30


class IssError(RuntimeError):
    pass


def get_json(path: str, params: dict[str, str] | None = None, *, base_url: str = BASE) -> dict[str, Any]:
    query = {"iss.meta": "off"}
    if params:
        query.update(params)
    request = urllib.request.Request(
        f"{base_url.rstrip(chr(47))}{path}?{urllib.parse.urlencode(query)}",
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; moex-portfolio-multitimeframe-research/0.1)",
            "Accept": "application/json",
        },
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30, context=create_iss_ssl_context()) as response:
                raw_body = response.read()
                if not raw_body.strip():
                    raise IssError(
                        f"ISS returned an empty body: HTTP {response.status}, "
                        f"content-type={response.headers.get('Content-Type')!r}, "
                        f"url={response.url}"
                    )
                try:
                    payload = json.loads(raw_body.decode("utf-8-sig"))
                except json.JSONDecodeError as parse_exc:
                    preview = raw_body[:500].decode("utf-8", errors="replace")
                    raise IssError(
                        f"ISS returned non-JSON content: HTTP {response.status}, "
                        f"content-type={response.headers.get('Content-Type')!r}, "
                        f"url={response.url}, body={preview!r}"
                    ) from parse_exc
            break
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1 + attempt)
    else:
        assert last_error is not None
        raise IssError(
            f"ISS request failed after 3 attempts: {type(last_error).__name__}: {last_error}"
        ) from last_error
    if not isinstance(payload, dict):
        raise IssError("Unexpected ISS response type")
    return payload


def table_rows(payload: dict[str, Any], block: str) -> list[dict[str, Any]]:
    table = payload.get(block)
    if not isinstance(table, dict) or not isinstance(table.get("columns"), list) or not isinstance(table.get("data"), list):
        raise IssError(f"Invalid ISS table: {block}")
    return [dict(zip(table["columns"], row)) for row in table["data"] if isinstance(row, list)]


def instrument_path(item: dict[str, Any], suffix: str) -> str:
    return (
        f"/engines/{item['engine']}/markets/{item['market']}/boards/{item['board']}"
        f"/securities/{urllib.parse.quote(item['symbol'], safe='')}/{suffix}.json"
    )


def load_candidates(path: str = "reports/m1_universe.json", limit: int = 40) -> list[dict[str, Any]]:
    source = Path(path)
    if not source.exists():
        raise RuntimeError(f"M1 universe report missing: {path}")
    report = json.loads(source.read_text(encoding="utf-8"))
    candidates = [row for row in report.get("eligible", []) if row.get("category") == "share"]
    candidates.sort(key=lambda row: float(row.get("avg_daily_turnover") or 0), reverse=True)
    return candidates[:limit]


def candle_bounds(item: dict[str, Any], interval: int) -> dict[str, Any]:
    payload = get_json(instrument_path(item, "candleborders"), {"interval": str(interval)})
    rows = table_rows(payload, "borders")
    rows = [row for row in rows if int(row.get("interval") or 0) == interval]
    if not rows:
        return {"available": False, "first_candle": None, "last_candle": None, "reported_rows": 0}
    starts = [str(row.get("begin")) for row in rows if row.get("begin")]
    ends = [str(row.get("end")) for row in rows if row.get("end")]
    return {
        "available": bool(starts),
        "first_candle": min(starts) if starts else None,
        "last_candle": max(ends or starts) if (ends or starts) else None,
        "reported_rows": len(rows),
        "raw_bounds": rows,
    }


def fetch_candles(item: dict[str, Any], interval: int, start: str, end: str) -> dict[str, Any]:
    path = instrument_path(item, "candles")
    raw: list[dict[str, Any]] = []
    offset = 0
    pages = 0
    while pages < MAX_PAGES:
        payload = get_json(path, {
            "from": start, "till": end, "interval": str(interval),
            "candles.columns": "begin,open,high,low,close,volume",
            "candles.limit": str(PAGE_SIZE), "start": str(offset),
        })
        batch = table_rows(payload, "candles")
        raw.extend(batch)
        pages += 1
        if len(batch) < PAGE_SIZE:
            break
        offset += len(batch)

    # MOEX ISS limits a single candle query to MAX_PAGES * PAGE_SIZE rows.
    # Split long, capped windows into non-overlapping date ranges and fetch each
    # range independently. This preserves the complete five-year hourly history.
    if pages == MAX_PAGES and len(raw) >= PAGE_SIZE * MAX_PAGES and MAX_PAGES >= 30:
        first = date.fromisoformat(start)
        last = date.fromisoformat(end)
        if (last - first).days > 30:
            midpoint = first + timedelta(days=(last - first).days // 2)
            left = fetch_candles(item, interval, first.isoformat(), midpoint.isoformat())
            right_start = (midpoint + timedelta(days=1)).isoformat()
            right = fetch_candles(item, interval, right_start, last.isoformat())
            combined = left["candles"] + right["candles"]
            combined.sort(key=lambda row: row["begin"])
            stamps = [row["begin"] for row in combined]
            return {
                "interval": interval, "requested_from": start, "requested_till": end,
                "raw_candle_count": left["raw_candle_count"] + right["raw_candle_count"],
                "valid_candle_count": len(combined),
                "invalid_ohlcv_rows": left["invalid_ohlcv_rows"] + right["invalid_ohlcv_rows"],
                "duplicate_timestamps": len(stamps) - len(set(stamps)),
                "first_candle": stamps[0] if stamps else None,
                "last_candle": stamps[-1] if stamps else None,
                "page_count": left["page_count"] + right["page_count"],
                "page_limit_reached": left["page_limit_reached"] or right["page_limit_reached"],
                "candles": combined,
            }

    clean: list[dict[str, Any]] = []
    invalid = 0
    for row in raw:
        try:
            stamp = str(row["begin"])
            o, h, low, close = (float(row[key]) for key in ("open", "high", "low", "close"))
            volume = float(row.get("volume") or 0)
            if not stamp or not all(math.isfinite(x) for x in (o, h, low, close, volume)):
                raise ValueError("non-finite OHLCV")
            if min(o, h, low, close) <= 0 or volume < 0 or low > min(o, close) or h < max(o, close) or low > h:
                raise ValueError("invalid OHLCV")
            clean.append({"begin": stamp, "open": o, "high": h, "low": low, "close": close, "volume": volume})
        except (KeyError, TypeError, ValueError):
            invalid += 1
    clean.sort(key=lambda row: row["begin"])
    stamps = [row["begin"] for row in clean]
    duplicates = len(stamps) - len(set(stamps))
    return {
        "interval": interval, "requested_from": start, "requested_till": end,
        "raw_candle_count": len(raw), "valid_candle_count": len(clean),
        "invalid_ohlcv_rows": invalid, "duplicate_timestamps": duplicates,
        "first_candle": stamps[0] if stamps else None,
        "last_candle": stamps[-1] if stamps else None,
        "page_count": pages, "page_limit_reached": pages == MAX_PAGES and len(raw) >= PAGE_SIZE * MAX_PAGES,
        "candles": clean,
    }


def _write_candle_csv(path: Path, candles: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["begin", "open", "high", "low", "close", "volume"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(candles)


def _hourly_daily_alignment(hourly: list[dict[str, Any]], daily: list[dict[str, Any]]) -> dict[str, Any]:
    hourly_dates = {str(row["begin"])[:10] for row in hourly}
    daily_dates = {str(row["begin"])[:10] for row in daily}
    missing_hourly_dates = sorted(daily_dates - hourly_dates)
    hourly_counts: dict[str, int] = {}
    for row in hourly:
        day = str(row["begin"])[:10]
        hourly_counts[day] = hourly_counts.get(day, 0) + 1
    counts = sorted(hourly_counts.values())
    return {
        "daily_sessions": len(daily_dates),
        "hourly_observed_sessions": len(hourly_dates),
        "daily_sessions_without_hourly_candles": missing_hourly_dates,
        "daily_sessions_without_hourly_candle_count": len(missing_hourly_dates),
        "hourly_candles_per_observed_date_min": min(counts) if counts else 0,
        "hourly_candles_per_observed_date_max": max(counts) if counts else 0,
        "hourly_candles_per_observed_date_median": counts[len(counts) // 2] if counts else 0,
        "note": "Compares hourly dates only against dates with an actual daily candle; does not assume every clock hour must trade.",
    }


def probe(max_instruments: int = 40, days: int = 365) -> dict[str, Any]:
    candidates = load_candidates(limit=max_instruments)
    today = date.today()
    start = (today - timedelta(days=days)).isoformat()
    end = today.isoformat()
    instruments = []
    candle_dir = Path("reports/multi_timeframe_candles")
    candle_dir.mkdir(parents=True, exist_ok=True)
    for item in candidates:
        symbol = item["symbol"]
        row: dict[str, Any] = {
            "symbol": symbol, "engine": item["engine"],
            "market": item["market"], "board": item["board"],
        }
        try:
            hourly_data = fetch_candles(item, INTERVALS["hourly"], start, end)
            daily_data = fetch_candles(item, INTERVALS["daily"], start, end)
            _write_candle_csv(candle_dir / f"{symbol}_hourly.csv", hourly_data["candles"])
            _write_candle_csv(candle_dir / f"{symbol}_daily.csv", daily_data["candles"])
            row["hourly_sample"] = {key: value for key, value in hourly_data.items() if key != "candles"}
            row["daily_sample"] = {key: value for key, value in daily_data.items() if key != "candles"}
            row["hourly_daily_alignment"] = _hourly_daily_alignment(
                hourly_data["candles"], daily_data["candles"]
            )
            row["status"] = (
                "ok" if hourly_data["candles"] and daily_data["candles"]
                else "missing_hourly_or_daily_data"
            )
        except Exception as exc:
            row["status"] = "fetch_error"
            row["error"] = f"{type(exc).__name__}: {exc}"
        instruments.append(row)
        print(json.dumps({
            "symbol": symbol, "status": row["status"],
            "hourly_sample": row.get("hourly_sample"),
            "daily_sample": row.get("daily_sample"),
            "hourly_daily_alignment": row.get("hourly_daily_alignment"),
        }, ensure_ascii=False))
    return {
        "run_date": today.isoformat(), "source": BASE, "read_only": True,
        "execution_enabled": False, "interval_codes": INTERVALS,
        "requested_window": {"from": start, "till": end, "calendar_days": days},
        "selection": {"m1_eligible_share_candidates": len(load_candidates(limit=100000)),
                      "probed": len(candidates), "probe_limit": max_instruments},
        "limitations": [
            "M1 sample is bounded and is not the full MOEX share universe.",
            "Daily and hourly candles are fetched independently from MOEX ISS; weekly/monthly bars will be derived from validated daily candles.",
            "Hourly dates are compared with actual daily trading dates; no fixed hourly schedule is assumed.",
            "Corporate-action and dividend adjustments are not verified.",
            "This probe does not calculate strategy returns or simulate orders.",
        ],
        "candle_files": "reports/multi_timeframe_candles/{SYMBOL}_{hourly|daily}.csv",
        "instruments": instruments,
    }

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-instruments", type=int, default=40)
    parser.add_argument("--days", type=int, default=365)
    args = parser.parse_args()
    if args.max_instruments < 1 or args.days < 1:
        parser.error("--max-instruments and --days must be positive")
    report = probe(args.max_instruments, args.days)
    out = Path("reports")
    out.mkdir(exist_ok=True)
    (out / "multi_timeframe_data_probe.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (out / "multi_timeframe_data_probe.csv").open("w", newline="", encoding="utf-8") as handle:
        fields = ["symbol", "board", "status", "hourly_candles", "daily_candles",
                  "hourly_missing_daily_sessions", "hourly_invalid", "daily_invalid",
                  "hourly_duplicates", "daily_duplicates", "error"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in report["instruments"]:
            hourly = row.get("hourly_sample") or {}
            daily = row.get("daily_sample") or {}
            alignment = row.get("hourly_daily_alignment") or {}
            writer.writerow({
                "symbol": row["symbol"], "board": row["board"], "status": row["status"],
                "hourly_candles": hourly.get("valid_candle_count", 0),
                "daily_candles": daily.get("valid_candle_count", 0),
                "hourly_missing_daily_sessions": alignment.get("daily_sessions_without_hourly_candle_count", ""),
                "hourly_invalid": hourly.get("invalid_ohlcv_rows", 0),
                "daily_invalid": daily.get("invalid_ohlcv_rows", 0),
                "hourly_duplicates": hourly.get("duplicate_timestamps", 0),
                "daily_duplicates": daily.get("duplicate_timestamps", 0),
                "error": row.get("error", ""),
            })
    ok = sum(row["status"] == "ok" for row in report["instruments"])
    print(f"RESULT: {ok}/{len(report['instruments'])} instruments returned hourly candles")
    return 0 if report["instruments"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
