"""Dynamic, read-only selector for liquid MOEX FORTS futures contracts.

Ranks the live session by turnover, rejects stale/empty quotes, excludes crypto
underlyings, and keeps only the most active expiry per underlying family.
No orders, production ledgers, or schedules are touched.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

ISS_URL = "https://iss.moex.com/iss/engines/futures/markets/forts/securities.json"
DEFAULT_COLUMNS = (
    "SECID,SHORTNAME,LAST,NUMTRADES,VOLTODAY,VALTODAY,OPENPOSITION,UPDATETIME"
)
# FORTS month codes: F,G,H,J,K,M,N,Q,U,V,X,Z followed by expiry year.
EXPIRY_SUFFIX = re.compile(r"([FGHJKMNQUVXZ])(\d{1,2})$")
CRYPTO_TERMS = ("BITCOIN", "BTC", "ETHEREUM", "ETH", "CRYPTO", "КРИПТО", "БИТКОИН")


def _number(value: Any) -> float:
    try:
        result = float(value)
        return result if result == result else 0.0
    except (TypeError, ValueError):
        return 0.0


def _parse_update(value: Any) -> datetime | None:
    if not value:
        return None
    raw = str(value).strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone(timedelta(hours=3)))
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def _family(secid: str) -> str:
    match = EXPIRY_SUFFIX.search(secid.upper())
    return secid.upper()[: match.start()] if match else secid.upper()


def _is_crypto(secid: str, shortname: str) -> bool:
    text = f"{secid} {shortname}".upper()
    return any(term in text for term in CRYPTO_TERMS)


def select_liquid_contracts(
    *,
    limit: int = 12,
    min_trades: int = 100,
    max_quote_age_minutes: int = 20,
    now: datetime | None = None,
    session: Any | None = None,
) -> dict:
    """Return one currently active expiry per underlying, ranked by turnover."""
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    if min_trades < 1:
        raise ValueError("min_trades must be positive")
    if max_quote_age_minutes < 1:
        raise ValueError("max_quote_age_minutes must be positive")

    http = session or requests.Session()
    response = http.get(
        ISS_URL,
        params={
            "iss.meta": "off",
            "iss.only": "securities,marketdata",
            "securities.columns": "SECID,SHORTNAME",
            "marketdata.columns": DEFAULT_COLUMNS,
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    securities = payload.get("securities", {})
    marketdata = payload.get("marketdata", {})
    if not isinstance(securities, dict) or not isinstance(marketdata, dict):
        raise ValueError("MOEX ISS response is missing securities/marketdata blocks")

    def rows(block: dict) -> list[dict]:
        columns = block.get("columns", [])
        return [dict(zip(columns, row)) for row in block.get("data", [])]

    names = {str(r.get("SECID", "")).upper(): str(r.get("SHORTNAME", ""))
             for r in rows(securities)}
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    max_age = timedelta(minutes=max_quote_age_minutes)

    accepted: list[dict] = []
    rejected = {
        "crypto": 0, "missing_price": 0, "no_trades": 0,
        "no_volume_or_turnover": 0, "stale_or_missing_timestamp": 0,
    }
    for item in rows(marketdata):
        secid = str(item.get("SECID", "")).strip()
        secid_key = secid.upper()
        if not secid:
            continue
        shortname = names.get(secid_key, "")
        if _is_crypto(secid, shortname):
            rejected["crypto"] += 1
            continue
        last = _number(item.get("LAST"))
        trades = int(_number(item.get("NUMTRADES")))
        volume = _number(item.get("VOLTODAY"))
        turnover = _number(item.get("VALTODAY"))
        updated = _parse_update(item.get("UPDATETIME"))
        if last <= 0:
            rejected["missing_price"] += 1
            continue
        if trades < min_trades:
            rejected["no_trades"] += 1
            continue
        if volume <= 0 or turnover <= 0:
            rejected["no_volume_or_turnover"] += 1
            continue
        if updated is None or updated > current or current - updated > max_age:
            rejected["stale_or_missing_timestamp"] += 1
            continue
        accepted.append({
            "secid": secid,
            "shortname": shortname,
            "underlying": _family(secid_key),
            "last": last,
            "numtrades": trades,
            "volume": volume,
            "turnover_rub": turnover,
            "openposition": _number(item.get("OPENPOSITION")),
            "updated_at": item.get("UPDATETIME"),
        })

    # Avoid counting adjacent expiries of one underlying as independent markets.
    best_by_family: dict[str, dict] = {}
    for item in accepted:
        family = item["underlying"]
        previous = best_by_family.get(family)
        if previous is None or (item["turnover_rub"], item["numtrades"]) > (
            previous["turnover_rub"], previous["numtrades"]
        ):
            best_by_family[family] = item

    selected = sorted(
        best_by_family.values(),
        key=lambda item: (item["turnover_rub"], item["numtrades"]),
        reverse=True,
    )[:limit]
    return {
        "schema_version": 1,
        "source": "MOEX ISS",
        "retrieved_at_utc": current.isoformat(),
        "selection_policy": {
            "limit": limit,
            "min_trades": min_trades,
            "max_quote_age_minutes": max_quote_age_minutes,
            "ranking": "VALTODAY descending, then NUMTRADES descending",
            "one_contract_per_underlying": True,
            "crypto_excluded": True,
        },
        "selected": selected,
        "rejected_counts": rejected,
        "candidate_count_after_filters": len(accepted),
        "underlying_count_after_deduplication": len(best_by_family),
        "limitations": [
            "This is a live-session liquidity snapshot, not a permanent whitelist.",
            "A single session's turnover does not prove durable liquidity.",
            "Contract multiplier, tick size, expiry and settlement metadata must be "
            "validated separately before any P/L calculation.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--min-trades", type=int, default=100)
    parser.add_argument("--max-quote-age-minutes", type=int, default=20)
    parser.add_argument("--output", default="carver-moex-universe.json")
    args = parser.parse_args()
    result = select_liquid_contracts(
        limit=args.limit,
        min_trades=args.min_trades,
        max_quote_age_minutes=args.max_quote_age_minutes,
    )
    path = Path(args.output)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "selected_count": len(result["selected"]),
        "tickers": [item["secid"] for item in result["selected"]],
        "output": str(path),
        "rejected_counts": result["rejected_counts"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
