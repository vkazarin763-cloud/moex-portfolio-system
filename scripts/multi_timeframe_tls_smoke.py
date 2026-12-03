#!/usr/bin/env python3
"""Read-only live MOEX ISS hourly access smoke test."""
from __future__ import annotations

import json
from datetime import date, timedelta

from multi_timeframe_data import candle_bounds, fetch_candles


def main() -> int:
    symbols = ["SBER", "GAZP", "LKOH", "VTBR", "YDEX"]
    start = (date.today() - timedelta(days=30)).isoformat()
    end = date.today().isoformat()
    report = []
    for symbol in symbols:
        instrument = {
            "engine": "stock",
            "market": "shares",
            "board": "TQBR",
            "symbol": symbol,
        }
        try:
            bounds = candle_bounds(instrument, 60)
            sample = fetch_candles(instrument, 60, start, end)
            report.append({
                "symbol": symbol,
                "hourly_bounds": bounds,
                "sample": {key: value for key, value in sample.items() if key != "candles"},
                "status": "ok" if sample["candles"] else "no_hourly_candles_in_window",
            })
        except Exception as exc:
            report.append({
                "symbol": symbol,
                "status": "fetch_error",
                "error": f"{type(exc).__name__}: {exc}",
            })
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not any(row["symbol"] == "SBER" and row["status"] == "ok" for row in report):
        raise SystemExit("SBER hourly data smoke test failed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
