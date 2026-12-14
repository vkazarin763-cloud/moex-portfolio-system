"""Read-only MOEX ISS data-availability probe for one exact futures contract.

This is a research utility only. It does not place orders or modify production ledgers.
It deliberately preserves raw ISS blocks instead of guessing contract metadata fields.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


BASE_URL = "https://iss.moex.com/iss/engines/futures/markets/forts/securities"
TICKER_RE = re.compile(r"^[A-Z0-9._-]{2,20}$")
ALLOWED_INTERVALS = {1, 10, 60, 24, 7, 31, 4}


def _get_json(session: Any, url: str, params: dict[str, Any] | None = None) -> dict:
    response = session.get(url, params=params, timeout=25)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("MOEX ISS response is not a JSON object")
    return payload


def probe_contract(
    ticker: str,
    *,
    interval: int = 24,
    session: Any | None = None,
) -> dict:
    """Fetch metadata and available candle borders for an exact futures ticker."""
    ticker = str(ticker or "").strip().upper()
    if not TICKER_RE.fullmatch(ticker):
        raise ValueError("Provide one exact MOEX futures ticker, e.g. SiZ6")
    if interval not in ALLOWED_INTERVALS:
        raise ValueError(f"Unsupported MOEX candle interval: {interval}")

    http = session or requests.Session()
    base = f"{BASE_URL}/{ticker}"
    metadata = _get_json(http, f"{base}.json", {"iss.meta": "off"})
    borders = _get_json(
        http,
        f"{base}/candleborders.json",
        {"interval": interval, "iss.meta": "off"},
    )

    blocks: dict[str, Any] = {}
    for label, payload in (("contract", metadata), ("candleborders", borders)):
        for name, value in payload.items():
            if isinstance(value, dict) and "columns" in value and "data" in value:
                blocks[name] = {
                    "columns": value["columns"],
                    "data": value["data"],
                }

    if not blocks.get("candleborders"):
        raise ValueError("MOEX ISS response contains no candleborders table")

    return {
        "schema_version": 1,
        "source": "MOEX ISS",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "ticker": ticker,
        "market": "futures/forts",
        "interval": interval,
        "raw_blocks": blocks,
        "limitations": [
            "Availability borders show date ranges, not proof that every candle exists.",
            "Contract multiplier, tick size, expiry, settlement and currency must be "
            "resolved from authoritative metadata before P/L calculations.",
            "No continuous contract is constructed; expiries and rolls require a "
            "separate explicit model.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", required=True, help="Exact MOEX futures series")
    parser.add_argument("--interval", type=int, default=24, choices=sorted(ALLOWED_INTERVALS))
    parser.add_argument("--output", default="carver-moex-data-probe.json")
    args = parser.parse_args()

    result = probe_contract(args.ticker, interval=args.interval)
    output = Path(args.output)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "ticker": result["ticker"],
        "interval": result["interval"],
        "output": str(output),
        "blocks": {
            name: len(block["data"])
            for name, block in result["raw_blocks"].items()
        },
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
