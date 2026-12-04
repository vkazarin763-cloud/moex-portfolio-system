#!/usr/bin/env python3
"""Read-only Finam Trade API news and intraday data feasibility probe.

No order endpoints are called. Credentials are read only from FINAM_API_SECRET.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

BASE_URL = os.environ.get("FINAM_API_BASE_URL", "https://api.finam.ru").rstrip("/")
TIMEOUT = 30


def iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def api_get(session: requests.Session, path: str, token: str, params: Any = None) -> dict[str, Any]:
    response = session.get(
        f"{BASE_URL}{path}",
        headers={"Authorization": f"Bearer {token}"},
        params=params,
        timeout=TIMEOUT,
    )
    if not response.ok:
        raise RuntimeError(f"GET {path} failed: HTTP {response.status_code}: {response.text[:500]}")
    return response.json()


def unwrap_number(value: Any) -> float | None:
    if isinstance(value, dict):
        value = value.get("value")
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def audit_bars(payload: dict[str, Any]) -> dict[str, Any]:
    bars = payload.get("bars") or []
    invalid = []
    timestamps = []
    for index, bar in enumerate(bars):
        ts = bar.get("timestamp")
        if ts:
            timestamps.append(ts)
        o, h, low, c = (
            unwrap_number(bar.get("open")),
            unwrap_number(bar.get("high")),
            unwrap_number(bar.get("low")),
            unwrap_number(bar.get("close")),
        )
        if None in (o, h, low, c) or h < max(o, c, low) or low > min(o, c, h):
            invalid.append(index)
    return {
        "count": len(bars),
        "first_timestamp": min(timestamps) if timestamps else None,
        "last_timestamp": max(timestamps) if timestamps else None,
        "duplicate_timestamps": len(timestamps) - len(set(timestamps)),
        "invalid_ohlc_rows": len(invalid),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--max-pages", type=int, default=50)
    parser.add_argument("--output-dir", default="probe-output")
    parser.add_argument("--symbols", default="SBER@MISX,GAZP@MISX,LKOH@MISX,ROSN@MISX,NVTK@MISX,GMKN@MISX,VTBR@MISX,MOEX@MISX")
    args = parser.parse_args()

    if not 1 <= args.days <= 30:
        parser.error("--days must be between 1 and 30")
    if not 1 <= args.max_pages <= 50:
        parser.error("--max-pages must be between 1 and 50")
    symbols = list(dict.fromkeys(s.strip() for s in args.symbols.split(",") if s.strip()))
    if not symbols or len(symbols) > 12:
        parser.error("--symbols must contain 1–12 comma-separated ticker@MIC symbols")

    secret = os.environ.get("FINAM_API_SECRET", "").strip()
    if not secret:
        print("FINAM_API_SECRET is not set; no API request was made.", file=sys.stderr)
        return 2

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=args.days)
    start_iso, end_iso = iso_utc(start), iso_utc(now)

    session = requests.Session()
    auth = session.post(
        f"{BASE_URL}/v1/sessions",
        json={"secret": secret},
        headers={"Content-Type": "application/json"},
        timeout=TIMEOUT,
    )
    if not auth.ok:
        raise RuntimeError(f"Finam authentication failed: HTTP {auth.status_code}: {auth.text[:500]}")
    token = auth.json().get("token")
    if not token:
        raise RuntimeError("Finam authentication response did not contain a token")

    sources = api_get(session, "/v1/news/sources", token)
    write_json(out / "news_sources.json", sources)

    news_items: list[dict[str, Any]] = []
    cursor = ""
    page_count = 0
    for page_no in range(1, args.max_pages + 1):
        params = [
            ("time_range.from", start_iso),
            ("time_range.to", end_iso),
            ("page_size", "100"),
        ]
        if cursor:
            params.append(("cursor", cursor))
        page = api_get(session, "/v1/news/history", token, params=params)
        page_count += 1
        items = page.get("items") or []
        news_items.extend(items)
        write_json(out / f"news_history_page_{page_no:02d}.json", page)
        cursor = page.get("next_cursor") or ""
        if not cursor or not items:
            break

    bars_audit: dict[str, Any] = {}
    for symbol in symbols:
        safe_symbol = symbol.replace("@", "_").replace("/", "_")
        for timeframe in ("TIME_FRAME_M1", "TIME_FRAME_M5"):
            bars_start = now - timedelta(days=min(args.days, 7) if timeframe == "TIME_FRAME_M1" else args.days)
            params = {
                "timeframe": timeframe,
                "interval.start_time": iso_utc(bars_start),
                "interval.end_time": end_iso,
            }
            bars = api_get(session, f"/v1/instruments/{symbol}/bars", token, params=params)
            write_json(out / f"bars_{safe_symbol}_{timeframe.lower()}.json", bars)
            bars_audit.setdefault(symbol, {})[timeframe] = audit_bars(bars)

    unique_news = {
        (item.get("source"), str(item.get("id")), str(item.get("version")))
        for item in news_items
    }
    linked = [item for item in news_items if item.get("symbols")]
    missing_published = [item for item in news_items if not item.get("published_at")]
    timestamps = [item.get("published_at") for item in news_items if item.get("published_at")]
    source_counts = Counter(item.get("source", "unknown") for item in news_items)
    symbol_counts = Counter(
        symbol
        for item in news_items
        for symbol in (item.get("symbols") or [])
    )

    summary = {
        "probe_created_at_utc": iso_utc(now),
        "requested_interval_utc": {"from_inclusive": start_iso, "to_exclusive": end_iso},
        "symbols": symbols,
        "news": {
            "pages_fetched": page_count,
            "items_fetched": len(news_items),
            "unique_source_id_version": len(unique_news),
            "items_with_linked_symbols": len(linked),
            "items_without_published_at": len(missing_published),
            "earliest_published_at_in_sample": min(timestamps) if timestamps else None,
            "latest_published_at_in_sample": max(timestamps) if timestamps else None,
            "source_counts": dict(source_counts),
            "top_linked_symbols": dict(symbol_counts.most_common(50)),
            "next_cursor_present": bool(cursor),
        },
        "bars": bars_audit,
        "important_timestamp_rule": (
            "For historical/backfill/GetNews responses, Finam documents received_at as response "
            "formation time, not original live receipt time. Only live SubscribeNews received_at "
            "can represent service receipt time."
        ),
        "execution_scope": "READ_ONLY: no order, account, position or broker execution endpoint called",
    }
    write_json(out / "probe_summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
