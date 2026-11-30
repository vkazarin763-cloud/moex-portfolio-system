#!/usr/bin/env python3
"""Fetch focused raw MOEX ISS candles around M2 price-quality flags.

Read-only diagnostic. It does not infer or confirm corporate actions.
"""
from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any
import urllib.parse

from m2_backtest import BASE, get_json, table_rows


def event_windows(report: dict[str, Any], padding_days: int = 3) -> list[dict[str, str]]:
    windows: list[dict[str, str]] = []
    for instrument in report.get("instruments", []):
        symbol = instrument.get("symbol")
        for event in instrument.get("events", []):
            dates = [event.get("date"), event.get("previous_date")]
            dates = [date.fromisoformat(x) for x in dates if x]
            if not symbol or not dates:
                continue
            start = min(dates) - timedelta(days=padding_days)
            end = max(dates) + timedelta(days=padding_days)
            windows.append({"symbol": symbol, "from": start.isoformat(), "till": end.isoformat()})
    return windows


def fetch_window(item: dict[str, Any], window: dict[str, str]) -> list[dict[str, Any]]:
    path = (f"/engines/{item['engine']}/markets/{item['market']}/boards/{item['board']}"
            f"/securities/{urllib.parse.quote(window['symbol'], safe='')}/candles.json")
    payload = get_json(path, {"from": window["from"], "till": window["till"],
                              "interval": "24",
                              "candles.columns": "begin,open,high,low,close,volume",
                              "candles.limit": "500"})
    rows = []
    for row in table_rows(payload, "candles"):
        try:
            rows.append({
                "date": str(row["begin"])[:10],
                "open": float(row["open"]), "high": float(row["high"]),
                "low": float(row["low"]), "close": float(row["close"]),
                "volume": float(row.get("volume") or 0),
            })
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(rows, key=lambda x: x["date"])


def main() -> int:
    quality_path = Path("reports/m2_data_quality.json")
    universe_path = Path("reports/m1_universe.json")
    if not quality_path.exists() or not universe_path.exists():
        raise RuntimeError("M1 and M2 data-quality reports are required")
    quality = json.loads(quality_path.read_text(encoding="utf-8"))
    universe = json.loads(universe_path.read_text(encoding="utf-8"))
    items = {x["symbol"]: x for x in universe.get("eligible", [])}
    windows = event_windows(quality)
    details = []
    for window in windows:
        item = items.get(window["symbol"])
        if not item:
            details.append({**window, "status": "instrument_metadata_missing", "candles": []})
            continue
        candles = fetch_window(item, window)
        details.append({**window, "status": "fetched" if candles else "no_candles",
                        "candles": candles})
    output = {
        "run_date": date.today().isoformat(),
        "source": BASE,
        "read_only": True,
        "interpretation": "Raw ISS candle context only. A flag is not proof of bad data or a corporate action.",
        "windows_requested": len(windows),
        "windows_with_candles": sum(x["status"] == "fetched" for x in details),
        "details": details,
    }
    out = Path("reports")
    (out / "m2_event_review.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    with (out / "m2_event_review.csv").open("w", newline="", encoding="utf-8") as handle:
        fields = ["symbol", "from", "till", "status", "date", "open", "high", "low", "close", "volume"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for detail in details:
            for candle in detail["candles"]:
                writer.writerow({**{k: detail.get(k) for k in ("symbol", "from", "till", "status")},
                                 **candle})
            if not detail["candles"]:
                writer.writerow({k: detail.get(k) for k in ("symbol", "from", "till", "status")})
    print(f"EVENT REVIEW: {output['windows_with_candles']}/{len(windows)} windows fetched")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
