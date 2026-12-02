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


def get_json(path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    query = {"iss.meta": "off"}
    if params:
        query.update(params)
    request = urllib.request.Request(
        f"{BASE}{path}?{urllib.parse.urlencode(query)}",
        headers={"User-Agent": "moex-portfolio-multitimeframe-research/0.1"},
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30, context=create_iss_ssl_context()) as response:
                payload = json.loads(response.read().decode("utf-8"))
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


def probe(max_instruments: int = 40, days: int = 365) -> dict[str, Any]:
    candidates = load_candidates(limit=max_instruments)
    today = date.today()
    start = (today - timedelta(days=days)).isoformat()
    end = today.isoformat()
    instruments = []
    for item in candidates:
        row: dict[str, Any] = {
            "symbol": item["symbol"], "engine": item["engine"],
            "market": item["market"], "board": item["board"],
        }
        try:
            row["hourly_bounds"] = candle_bounds(item, INTERVALS["hourly"])
            if row["hourly_bounds"]["available"]:
                data = fetch_candles(item, INTERVALS["hourly"], start, end)
                data.pop("candles")
                row["hourly_sample"] = data
            else:
                row["hourly_sample"] = {"valid_candle_count": 0, "requested_from": start, "requested_till": end}
            row["status"] = "ok" if row["hourly_sample"]["valid_candle_count"] else "no_hourly_data_in_requested_window"
        except Exception as exc:
            row["status"] = "fetch_error"
            row["error"] = f"{type(exc).__name__}: {exc}"
        instruments.append(row)
        print(json.dumps({"symbol": row["symbol"], "status": row["status"],
                          "hourly_bounds": row.get("hourly_bounds"),
                          "hourly_sample": row.get("hourly_sample")}, ensure_ascii=False))
    return {
        "run_date": today.isoformat(), "source": BASE, "read_only": True,
        "execution_enabled": False, "interval_codes": INTERVALS,
        "requested_window": {"from": start, "till": end, "calendar_days": days},
        "selection": {"m1_eligible_share_candidates": len(load_candidates(limit=100000)),
                      "probed": len(candidates), "probe_limit": max_instruments},
        "limitations": [
            "M1 sample is bounded and is not the full MOEX share universe.",
            "MOEX ISS candle borders describe reported availability; actual returned candles are separately counted.",
            "Hourly coverage can be shorter than daily coverage and may vary by instrument and board.",
            "Corporate-action and dividend adjustments are not verified.",
            "This probe does not calculate strategy returns or simulate orders.",
        ],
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
        fields = ["symbol", "board", "status", "first_candle", "last_candle",
                  "valid_candle_count", "invalid_ohlcv_rows", "duplicate_timestamps", "error"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in report["instruments"]:
            bounds = row.get("hourly_bounds") or {}
            sample = row.get("hourly_sample") or {}
            writer.writerow({
                "symbol": row["symbol"], "board": row["board"], "status": row["status"],
                "first_candle": bounds.get("first_candle"),
                "last_candle": sample.get("last_candle") or bounds.get("last_candle"),
                "valid_candle_count": sample.get("valid_candle_count", 0),
                "invalid_ohlcv_rows": sample.get("invalid_ohlcv_rows", 0),
                "duplicate_timestamps": sample.get("duplicate_timestamps", 0),
                "error": row.get("error", ""),
            })
    ok = sum(row["status"] == "ok" for row in report["instruments"])
    print(f"RESULT: {ok}/{len(report['instruments'])} instruments returned hourly candles")
    return 0 if report["instruments"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
