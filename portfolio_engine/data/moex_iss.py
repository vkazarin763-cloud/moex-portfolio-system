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


DEFAULT_ISS_URL = "https://iss.moex.com/iss"  # Public ISS endpoint; connectivity is probed separately.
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
        query = {"iss.meta": "off", **params}
        try:
            response = self.http.get(f"{self.base_url}/{path.lstrip('/')}",
                                     params=query, timeout=self.timeout)
            response.raise_for_status()
            payload = response.json()
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            raise MoexISSError(f"MOEX ISS HTTP {status} for {path}") from None
        except (requests.RequestException, ValueError) as exc:
            raise MoexISSError(
                f"MOEX ISS {type(exc).__name__} transport/JSON failure: {path}"
            ) from None
        # Keep the default columns/data JSON format. The extended format returns
        # a list of objects and is not compatible with the strict _rows parser.
        if not isinstance(payload, dict):
            raise MoexISSError("MOEX ISS returned an unexpected JSON shape")
        return payload

    def search_shares(self, query: str = "", *, limit: int = 100) -> tuple[MoexShare, ...]:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        page_size = min(limit, 100)
        # Use the stock-shares market instrument table, not the global
        # securities directory. The market-scoped table carries LISTLEVEL
        # and the primary trading-board metadata required by the portfolio
        # universe filter; the global directory can omit those market fields.
        params: dict[str, Any] = {
            "limit": page_size,
            "start": 0,
            "iss.only": "securities",
            # Restrict rows to the instrument's primary trading board. In this
            # market table the board identifier is BOARDID, not necessarily
            # PRIMARY_BOARDID as exposed by the global securities directory.
            "primary_board": 1,
        }
        if query.strip():
            params["q"] = query.strip()
        result: dict[str, MoexShare] = {}
        for _ in range(50):
            payload = self._get("engines/stock/markets/shares/securities.json", params)
            records = _rows(payload, "securities")
            if not records:
                break
            page_added = 0
            for raw_row in records:
                # ISS column labels are commonly uppercase on market-scoped
                # securities tables (SECID, LISTLEVEL, BOARDID), while the
                # global search endpoint historically used lowercase labels.
                # Normalize this adapter's share rows before reading fields.
                row = {str(name).lower(): value for name, value in raw_row.items()}
                secid = row.get("secid")
                if not secid:
                    continue
                key = str(secid)
                if key in result:
                    continue
                result[key] = MoexShare(
                    secid=key, shortname=str(row.get("shortname") or ""),
                    isin=str(row.get("isin") or ""), regnumber=str(row.get("regnumber") or ""),
                    emitent_id=_int(row.get("emitent_id")),
                    primary_boardid=str(row.get("primary_boardid") or row.get("boardid") or ""),
                    market=str(row.get("market") or ""), engine=str(row.get("engine") or ""),
                    lot_size=_int(row.get("lotsize")), currencyid=str(row.get("currencyid") or ""),
                    listing_level=_int(row.get("listlevel")),
                )
                page_added += 1
                if len(result) >= limit:
                    return tuple(result.values())
            # Some ISS responses are shorter than the requested page size.
            # Continue by the actual row count; stop if the server repeats a page.
            if page_added == 0 or limit <= page_size:
                break
            params["start"] += len(records)
        return tuple(result.values())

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
    def get_daily_candles(self, secid: str, *, date_from: str,
                          date_till: str, market: str = "shares", limit: int = 100, max_pages: int = 20
                          ) -> tuple["MoexDailyCandle", ...]:
        """Fetch completed daily candles with bounded pagination; no synthetic fills.

        Historical depth may be subscription-restricted. Fail closed on any API error.
        """
        import re
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_from or "") or not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}", date_till or "") or date_from > date_till:
            raise ValueError("date_from and date_till must be ordered YYYY-MM-DD dates")
        if (not secid.strip() or market not in {"shares", "index"}
                or not 1 <= limit <= 500 or not 1 <= max_pages <= 100):
            raise ValueError("valid secid, market, limit and max_pages are required")
        path = f"engines/stock/markets/{market}/securities/{secid}/candles.json"
        found: dict[datetime, MoexDailyCandle] = {}
        start = 0
        for _ in range(max_pages):
            payload = self._get(path, {"interval": 24, "from": date_from, "till": date_till,
                                      "start": start, "limit": limit, "iss.only": "candles"})
            rows = _rows(payload, "candles")
            for raw in rows:
                candle = _parse_daily_candle(raw)
                if candle.begin in found and found[candle.begin] != candle:
                    raise MoexISSError("MOEX ISS returned conflicting candles for one session")
                found[candle.begin] = candle
            if len(rows) < limit:
                break
            start += len(rows)
        else:
            raise MoexISSError("MOEX ISS candle pagination exceeded its safety limit")
        return tuple(found[key] for key in sorted(found)
                     if date_from <= found[key].begin.astimezone(MOSCOW).date().isoformat() <= date_till)



@dataclass(frozen=True)
class MoexDailyCandle:
    """One completed daily candle returned by MOEX ISS."""
    begin: datetime
    end: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    value: Decimal | None


def _parse_candle_time(value: Any) -> datetime:
    parsed = _parse_moex_time(value)
    if parsed is None:
        raise MoexISSError("MOEX ISS candle is missing its timestamp")
    return parsed


def _parse_daily_candle(row: dict[str, Any]) -> MoexDailyCandle:
    required = ("begin", "end", "open", "high", "low", "close", "volume")
    if any(row.get(key) in (None, "") for key in required):
        raise MoexISSError("MOEX ISS returned an incomplete daily candle")
    opening, high, low, close = (_decimal(row[k]) for k in ("open", "high", "low", "close"))
    volume, value = _decimal(row["volume"]), _decimal(row.get("value"))
    if (None in (opening, high, low, close, volume) or min(opening, high, low, close) <= 0
            or volume < 0 or high < max(opening, close, low)
            or low > min(opening, close, high)):
        raise MoexISSError("MOEX ISS returned invalid daily candle values")
    begin, end = _parse_candle_time(row["begin"]), _parse_candle_time(row["end"])
    if end < begin:
        raise MoexISSError("MOEX ISS candle end precedes its begin")
    return MoexDailyCandle(begin, end, opening, high, low, close, volume, value)

