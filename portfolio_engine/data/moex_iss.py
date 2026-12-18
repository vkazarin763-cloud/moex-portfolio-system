"""Read-only MOEX ISS adapter for share discovery and market-data snapshots.

The adapter consumes the public JSON ISS interface and preserves the exchange's
column metadata so upstream schema changes fail visibly instead of being guessed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

import requests


DEFAULT_ISS_URL = "https://iss.moex.com/iss"
MOSCOW = ZoneInfo("Europe/Moscow")


class MoexISSError(RuntimeError):
    """Sanitized MOEX ISS response or transport error."""


@dataclass(frozen=True)
class MoexShare:
    secid: str
    shortname: str
    isin: str
    regnumber: str
    emitent_id: Optional[int]
    primary_boardid: str
    market: str
    engine: str
    lot_size: Optional[int]
    currencyid: str
    listing_level: Optional[int]


@dataclass(frozen=True)
class MoexQuote:
    secid: str
    boardid: str
    last: Optional[Decimal]
    bid: Optional[Decimal]
    offer: Optional[Decimal]
    updated_at: Optional[str]
    observed_at: Optional[datetime] = None

    @property
    def spread_pct(self) -> Optional[Decimal]:
        if self.bid is None or self.offer is None or self.bid <= 0 or self.offer < self.bid:
            return None
        midpoint = (self.bid + self.offer) / Decimal("2")
        return (self.offer - self.bid) / midpoint * Decimal("100")


def _parse_moex_time(value: Any) -> Optional[datetime]:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise MoexISSError("MOEX ISS returned an invalid quote timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise MoexISSError("MOEX ISS returned an invalid quote timestamp") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=MOSCOW)
    return parsed.astimezone(timezone.utc)


def _rows(payload: dict[str, Any], block: str) -> list[dict[str, Any]]:
    section = payload.get(block)
    if not isinstance(section, dict):
        raise MoexISSError(f"MOEX ISS response is missing {block} block")
    columns, data = section.get("columns"), section.get("data")
    if not isinstance(columns, list) or not isinstance(data, list):
        raise MoexISSError(f"MOEX ISS {block} block has invalid columns/data")
    if any(not isinstance(row, list) or len(row) != len(columns) for row in data):
        raise MoexISSError(f"MOEX ISS {block} rows do not match declared columns")
    return [dict(zip(columns, row)) for row in data]


def _int(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise MoexISSError("MOEX ISS returned an invalid integer field") from None


def _decimal(value: Any) -> Optional[Decimal]:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise MoexISSError("MOEX ISS returned an invalid numeric field") from None


class MoexISSClient:
    def __init__(self, *, base_url: str = DEFAULT_ISS_URL,
                 session: Optional[requests.Session] = None, timeout: int = 20):
        self.base_url = base_url.rstrip("/")
        self.http = session or requests.Session()
        self.timeout = timeout

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        query = {"iss.meta": "off", "iss.json": "extended", **params}
        try:
            response = self.http.get(f"{self.base_url}/{path.lstrip('/')}",
                                     params=query, timeout=self.timeout)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError):
            raise MoexISSError(f"MOEX ISS request failed: {path}") from None
        # ISS extended JSON may be returned as [metadata, data] in some modes;
        # use standard object format to keep the parsing contract explicit.
        if not isinstance(payload, dict):
            raise MoexISSError("MOEX ISS returned an unexpected JSON shape")
        return payload

    def search_shares(self, query: str = "", *, limit: int = 100) -> tuple[MoexShare, ...]:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        params: dict[str, Any] = {
            "limit": limit,
            "is_trading": 1,
            "group_by": "group",
            "group_by_filter": "stock_shares",
            "iss.only": "securities",
        }
        if query.strip():
            params["q"] = query.strip()
        payload = self._get("securities.json", params)
        records = _rows(payload, "securities")
        result = []
        for row in records:
            secid = row.get("secid")
            if not secid:
                continue
            result.append(MoexShare(
                secid=str(secid), shortname=str(row.get("shortname") or ""),
                isin=str(row.get("isin") or ""), regnumber=str(row.get("regnumber") or ""),
                emitent_id=_int(row.get("emitent_id")),
                primary_boardid=str(row.get("primary_boardid") or ""),
                market=str(row.get("market") or ""), engine=str(row.get("engine") or ""),
                lot_size=_int(row.get("lotsize")), currencyid=str(row.get("currencyid") or ""),
                listing_level=_int(row.get("listlevel")),
            ))
        return tuple(result)

    def get_share_quote(self, secid: str, boardid: str) -> MoexQuote:
        if not secid.strip() or not boardid.strip():
            raise ValueError("secid and boardid are required")
        path = f"engines/stock/markets/shares/boards/{boardid}/securities/{secid}.json"
        payload = self._get(path, {"iss.only": "marketdata"})
        rows = _rows(payload, "marketdata")
        if len(rows) != 1:
            raise MoexISSError("MOEX ISS did not return exactly one quote row")
        row = rows[0]
        if row.get("SECID") != secid:
            raise MoexISSError("MOEX ISS quote SECID mismatch")
        return MoexQuote(
            secid=secid, boardid=boardid,
            last=_decimal(row.get("LAST")), bid=_decimal(row.get("BID")),
            offer=_decimal(row.get("OFFER")),
            updated_at=str(row.get("SYSTIME") or "") or None,
            observed_at=_parse_moex_time(row.get("SYSTIME")),
        )
