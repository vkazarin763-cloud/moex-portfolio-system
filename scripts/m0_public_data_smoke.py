#!/usr/bin/env python3
"""Read-only M0 proof against the public MOEX ISS API.

No credentials, account access, order endpoints, or trading actions are used.
The script discovers a share and a futures contract from MOEX catalogues,
then requests a small daily-candle window and validates basic OHLCV integrity.
"""
from __future__ import annotations

import json
import ssl
import sys

import certifi
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from typing import Any

BASE = "https://iss.moex.com/iss"
USER_AGENT = "moex-portfolio-system-m0-smoke/0.1"
WINDOW_START = (date.today() - timedelta(days=45)).isoformat()
WINDOW_END = date.today().isoformat()


class IssError(RuntimeError):
    pass


def get_json(path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    query = {"iss.meta": "off"}
    if params:
        query.update(params)
    url = f"{BASE}{path}?{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        context = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(request, timeout=25, context=context) as response:
            if response.status != 200:
                raise IssError(f"MOEX ISS returned HTTP {response.status}")
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise IssError(f"MOEX ISS request failed: {exc}") from exc
    if not isinstance(payload, dict):
        raise IssError("MOEX ISS returned an unexpected JSON shape")
    return payload


def table_rows(payload: dict[str, Any], block: str) -> list[dict[str, Any]]:
    table = payload.get(block)
    if not isinstance(table, dict):
        raise IssError(f"MOEX ISS response has no '{block}' table")
    columns = table.get("columns")
    data = table.get("data")
    if not isinstance(columns, list) or not isinstance(data, list):
        raise IssError(f"MOEX ISS '{block}' table has an invalid schema")
    return [dict(zip(columns, row)) for row in data if isinstance(row, list)]


def discover_candidates(engine: str, market: str, board: str) -> list[str]:
    path = f"/engines/{engine}/markets/{market}/boards/{board}/securities.json"
    payload = get_json(path, {"securities.columns": "SECID,SHORTNAME"})
    rows = table_rows(payload, "securities")
    symbols = [str(row.get("SECID", "")).strip() for row in rows]
    return [symbol for symbol in symbols if symbol][:20]


def valid_candles(rows: list[dict[str, Any]]) -> tuple[bool, str]:
    if not rows:
        return False, "empty candle set"
    checked = 0
    for row in rows:
        values = []
        for field in ("open", "high", "low", "close"):
            try:
                value = float(row[field])
            except (KeyError, TypeError, ValueError):
                return False, f"missing or invalid {field}"
            if value <= 0:
                return False, f"non-positive {field}"
            values.append(value)
        low, high = values[2], values[1]
        if low > min(values[0], values[3]) or high < max(values[0], values[3]) or low > high:
            return False, "inconsistent OHLC range"
        try:
            volume = float(row.get("volume") or 0)
        except (TypeError, ValueError):
            return False, "invalid volume"
        if volume < 0:
            return False, "negative volume"
        checked += 1
    return checked > 0, f"{checked} valid candles"


def probe_instrument(label: str, engine: str, market: str, board: str) -> dict[str, Any]:
    candidates = discover_candidates(engine, market, board)
    if not candidates:
        raise IssError(f"No instruments discovered for {label} ({engine}/{market}/{board})")

    failures: list[str] = []
    for symbol in candidates:
        path = f"/engines/{engine}/markets/{market}/boards/{board}/securities/{urllib.parse.quote(symbol, safe='')}/candles.json"
        try:
            payload = get_json(path, {
                "from": WINDOW_START,
                "till": WINDOW_END,
                "interval": "24",
                "candles.columns": "begin,open,high,low,close,volume",
            })
            rows = table_rows(payload, "candles")
            ok, reason = valid_candles(rows)
            if ok:
                dates = [str(row.get("begin", "")) for row in rows]
                return {
                    "category": label,
                    "engine": engine,
                    "market": market,
                    "board": board,
                    "instrument": symbol,
                    "candles": len(rows),
                    "first_candle": min(dates),
                    "last_candle": max(dates),
                    "quality": reason,
                }
            failures.append(f"{symbol}: {reason}")
        except IssError as exc:
            failures.append(f"{symbol}: {exc}")
    raise IssError(f"No usable {label} candle series among {len(candidates)} candidates; " + "; ".join(failures[:3]))


def main() -> int:
    print("M0 PUBLIC DATA SMOKE — READ ONLY")
    print(f"Source: {BASE}")
    print(f"Daily candle window: {WINDOW_START} .. {WINDOW_END}")
    print("Credentials: none")
    print("Trading actions: disabled")
    results = []
    for args in (
        ("share", "stock", "shares", "TQBR"),
        ("future", "futures", "forts", "RFUD"),
    ):
        result = probe_instrument(*args)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    print("RESULT: PASS — share and futures catalogues plus valid daily candles verified")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except IssError as exc:
        print(f"RESULT: FAIL — {exc}", file=sys.stderr)
        raise SystemExit(1)
