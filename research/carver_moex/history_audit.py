"""Read-only daily-candle history quality audit for exact MOEX FORTS contracts.

Fetches real ISS candles with offset pagination. It reports observable data defects
without pretending that weekends/holidays are missing trading sessions.
No continuous series, P/L, orders, or production integrations are created.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import requests

BASE_URL = "https://iss.moex.com/iss/engines/futures/markets/forts/securities"
CANDLE_COLUMNS = "begin,end,open,close,high,low,volume,value"
PAGE_SIZE = 500


def _rows(block: dict) -> list[dict]:
    columns = block.get("columns", [])
    return [dict(zip(columns, row)) for row in block.get("data", [])]


def fetch_daily_candles(
    ticker: str,
    from_date: str,
    till_date: str,
    *,
    session: Any | None = None,
    page_size: int = PAGE_SIZE,
    max_pages: int = 1000,
    max_retries: int = 8,
    retry_backoff_seconds: float = 3.0,
    max_retry_delay_seconds: float = 60.0,
    request_timeout: tuple[float, float] = (20, 90),
    sleep: Any = time.sleep,
) -> list[dict]:
    """Fetch all available daily candles in a date range, using ISS start offsets."""
    ticker = str(ticker or "").strip()
    if not ticker or len(ticker) > 20 or not ticker.replace(".", "").replace("_", "").replace("-", "").isalnum():
        raise ValueError("Provide one exact MOEX futures ticker")
    start_date = date.fromisoformat(from_date)
    end_date = date.fromisoformat(till_date)
    if start_date > end_date:
        raise ValueError("from_date must not be after till_date")
    if not 1 <= page_size <= 500:
        raise ValueError("page_size must be between 1 and 500")

    http = session or requests.Session()
    url = f"{BASE_URL}/{ticker}/candles.json"
    all_rows: list[dict] = []
    offset = 0
    for _ in range(max_pages):
        params = {
            "iss.meta": "off",
            "interval": 24,
            "from": from_date,
            "till": till_date,
            "start": offset,
            "iss.only": "candles",
            "candles.columns": CANDLE_COLUMNS,
        }
        # Retry transient network/HTTP failures without disabling TLS verification.
        for attempt in range(max_retries):
            try:
                response = http.get(url, params=params, timeout=request_timeout)
                response.raise_for_status()
                break
            except requests.RequestException as exc:
                # Retry only failures that may clear without changing the request.
                # Bad tickers/parameters (4xx other than 408/429) fail immediately.
                status = getattr(getattr(exc, "response", None), "status_code", None)
                transient_http = status in (408, 425, 429) or (status is not None and 500 <= status <= 599)
                transient_network = isinstance(
                    exc,
                    (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError),
                )
                if not (transient_http or transient_network) or attempt + 1 >= max_retries:
                    raise
                retry_after = None
                response_obj = getattr(exc, "response", None)
                if response_obj is not None:
                    retry_after = response_obj.headers.get("Retry-After")
                try:
                    server_delay = float(retry_after) if retry_after is not None else 0.0
                except (TypeError, ValueError):
                    server_delay = 0.0
                delay = min(max_retry_delay_seconds, max(server_delay, retry_backoff_seconds * (2 ** attempt)))
                print(
                    f"{ticker}: transient ISS failure ({type(exc).__name__}, attempt {attempt + 1}/{max_retries}); retrying in {delay:.0f}s",
                    flush=True,
                )
                sleep(delay)
        payload = response.json()
        block = payload.get("candles", {})
        if not isinstance(block, dict):
            raise ValueError("MOEX ISS response is missing candles block")
        page = _rows(block)
        if not page:
            break
        all_rows.extend(page)
        offset += len(page)
        if len(page) < page_size:
            break
    else:
        raise RuntimeError("Maximum ISS candle pages reached; refusing partial silent result")
    return all_rows


def audit_candles(ticker: str, candles: list[dict]) -> dict:
    """Summarize candle integrity and flag observable anomalies."""
    normalized = []
    invalid_ohlc = 0
    missing_fields = 0
    nonpositive_close = 0
    zero_volume = 0
    required = ("begin", "open", "close", "high", "low", "volume")
    for row in candles:
        if any(row.get(key) in (None, "") for key in required):
            missing_fields += 1
            continue
        try:
            values = {key: float(row[key]) for key in ("open", "close", "high", "low", "volume")}
            day = date.fromisoformat(str(row["begin"])[:10])
        except (TypeError, ValueError):
            missing_fields += 1
            continue
        if values["close"] <= 0:
            nonpositive_close += 1
        if values["volume"] <= 0:
            zero_volume += 1
        if (
            values["high"] < max(values["open"], values["close"], values["low"])
            or values["low"] > min(values["open"], values["close"], values["high"])
        ):
            invalid_ohlc += 1
        normalized.append((day, row))

    dates = [item[0] for item in normalized]
    duplicate_dates = sorted({d.isoformat() for d in dates if dates.count(d) > 1})
    ordered = dates == sorted(dates)
    # A >4 calendar-day interval is a review flag, not proof of missing sessions:
    # official exchange holidays and contract-specific trading calendars matter.
    long_gaps = []
    unique_dates = sorted(set(dates))
    for previous, current in zip(unique_dates, unique_dates[1:]):
        days = (current - previous).days
        if days > 4:
            long_gaps.append({
                "after": previous.isoformat(),
                "before": current.isoformat(),
                "calendar_days": days,
            })
    return {
        "ticker": ticker,
        "rows_received": len(candles),
        "valid_rows_for_checks": len(normalized),
        "first_candle": min(dates).isoformat() if dates else None,
        "last_candle": max(dates).isoformat() if dates else None,
        "duplicate_dates": duplicate_dates,
        "chronological_order": ordered,
        "missing_required_fields": missing_fields,
        "nonpositive_close": nonpositive_close,
        "zero_volume_rows": zero_volume,
        "invalid_ohlc_rows": invalid_ohlc,
        "long_calendar_gaps_for_review": long_gaps,
        "limitations": [
            "Long calendar gaps are review flags, not proof of missing trading sessions.",
            "A proper exchange trading calendar is required to classify missing sessions.",
            "This audit does not adjust futures rolls or validate contract multipliers/tick values.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tickers", nargs="+", required=True)
    parser.add_argument("--from-date", required=True)
    parser.add_argument("--till-date", required=True)
    parser.add_argument("--output", default="carver-moex-history-audit.json")
    args = parser.parse_args()
    reports = []
    for ticker in args.tickers:
        candles = fetch_daily_candles(ticker, args.from_date, args.till_date)
        reports.append(audit_candles(ticker, candles))
    result = {
        "schema_version": 1,
        "source": "MOEX ISS",
        "interval": "daily",
        "from": args.from_date,
        "till": args.till_date,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "contracts": reports,
    }
    output = Path(args.output)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "output": str(output),
        "contracts": [
            {
                "ticker": item["ticker"],
                "rows": item["rows_received"],
                "zero_volume": item["zero_volume_rows"],
                "invalid_ohlc": item["invalid_ohlc_rows"],
                "duplicates": len(item["duplicate_dates"]),
                "long_gaps_to_review": len(item["long_calendar_gaps_for_review"]),
            }
            for item in reports
        ],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
