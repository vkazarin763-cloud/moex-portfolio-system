"""Read-only Finam Trade API adapter for account discovery and reconciliation.

This module intentionally has no order-placement method. It uses the documented
REST facade so account access can be verified before an execution adapter exists.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Optional
from datetime import datetime, timezone

import requests

from ..data.finam_news import FinamNewsEvent, normalize_news_page


DEFAULT_BASE_URL = "https://api.finam.ru"


class FinamAPIError(RuntimeError):
    """A sanitized Finam API error. Never includes credentials or response bodies."""


class FinamNewsPageLimitError(FinamAPIError):
    """News page budget exhausted; carries normalized partial data and is never complete."""

    def __init__(self, events: tuple[FinamNewsEvent, ...], pages_fetched: int):
        super().__init__("Finam news history page limit reached; result is incomplete")
        self.events = events
        self.pages_fetched = pages_fetched


@dataclass(frozen=True, repr=False)
class FinamSession:
    access_token: str
    account_ids: tuple[str, ...]
    readonly: bool


@dataclass(frozen=True, repr=False)
class BrokerPosition:
    symbol: str
    quantity: Decimal
    average_price: Optional[Decimal]
    current_price: Optional[Decimal]


@dataclass(frozen=True, repr=False)
class BrokerAccountSnapshot:
    account_id: str
    account_type: str
    status: str
    equity: Optional[Decimal]
    unrealized_profit: Optional[Decimal]
    cash: tuple[tuple[str, Decimal], ...]
    positions: tuple[BrokerPosition, ...]


def _decimal(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    if isinstance(value, Mapping):
        value = value.get("value")
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise FinamAPIError("Finam returned a malformed decimal field") from None


class FinamReadOnlyClient:
    def __init__(self, secret: str, *, base_url: str = DEFAULT_BASE_URL,
                 session: Optional[requests.Session] = None, timeout: int = 15):
        if not secret or not secret.strip():
            raise ValueError("Finam API secret is required")
        self._secret = secret.strip()
        self._base_url = base_url.rstrip("/")
        if self._base_url != DEFAULT_BASE_URL:
            raise ValueError("Unexpected API endpoint")
        self._http = session or requests.Session()
        self._http.trust_env = False
        self._readonly = False
        self._timeout = timeout
        self._access_token: Optional[str] = None
        self._account_ids: tuple[str, ...] = ()

    @classmethod
    def from_env(cls) -> "FinamReadOnlyClient":
        secret = os.environ.get("FINAM_API_SECRET", "")
        if not secret:
            raise ValueError("FINAM_API_SECRET is not configured")
        return cls(secret)

    def _request(self, method: str, path: str, *, token: Optional[str] = None,
                 json: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            response = self._http.request(method, self._base_url + path,
                                          headers=headers, json=json, timeout=self._timeout,
                                          allow_redirects=False, verify=True)
            if getattr(response, "is_redirect", False):
                raise ValueError
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError):
            # Do not propagate request objects, headers, response bodies or secrets.
            raise FinamAPIError("Finam API request failed") from None
        if not isinstance(payload, dict):
            raise FinamAPIError("Finam API returned an unexpected response")
        return payload

    def authenticate(self) -> FinamSession:
        self._readonly = False
        self._access_token = None
        auth = self._request("POST", "/v1/sessions", json={"secret": self._secret})
        token = auth.get("token")
        if not isinstance(token, str) or not token:
            raise FinamAPIError("Finam authentication response did not contain a token")
        details = self._request("POST", "/v1/sessions/details", json={"token": token})
        ids = details.get("account_ids")
        if not isinstance(ids, list) or not all(isinstance(x, str) and x for x in ids):
            raise FinamAPIError("Finam token details did not contain valid account IDs")
        readonly = details.get("readonly")
        if not isinstance(readonly, bool):
            raise FinamAPIError("Finam token details did not declare readonly status")
        self._access_token = token
        self._readonly = readonly
        self._account_ids = tuple(ids)
        return FinamSession(token, self._account_ids, readonly)


    def get_news_history(self, start: datetime, end: datetime, *,
                         symbols: tuple[str, ...] = (), sources: tuple[str, ...] = (),
                         page_size: int = 50, cursor: str = "") -> dict[str, Any]:
        """Fetch one page of Finam news using publication-time bounds (UTC)."""
        if not self._access_token:
            raise FinamAPIError("Authenticate before requesting news")
        if start.tzinfo is None or end.tzinfo is None or start >= end:
            raise ValueError("News interval must be timezone-aware and start before end")
        if not 1 <= page_size <= 100:
            raise ValueError("page_size must be between 1 and 100")
        start_utc, end_utc = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        params = {
            "time_range.from": start_utc.isoformat().replace("+00:00", "Z"),
            "time_range.to": end_utc.isoformat().replace("+00:00", "Z"),
            "page_size": page_size,
            "cursor": cursor,
        }
        if symbols:
            params["filter.symbols"] = list(symbols)
        if sources:
            params["filter.sources"] = list(sources)
        try:
            response = self._http.request(
                "GET", self._base_url + "/v1/news/history",
                headers={"Accept": "application/json", "Authorization": f"Bearer {self._access_token}"},
                params=params, timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError):
            raise FinamAPIError("Finam news-history request failed") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            raise FinamAPIError("Finam returned a malformed news-history response")
        return payload

    def get_all_news_history(self, start: datetime, end: datetime, *,
                             symbols: tuple[str, ...] = (), sources: tuple[str, ...] = (),
                             page_size: int = 100, max_pages: int = 20) -> tuple[FinamNewsEvent, ...]:
        """Fetch and normalize bounded GetNewsHistory pages, retaining latest versions.

        A repeated cursor or exhausted page budget fails closed rather than silently
        returning a partial history as complete.
        """
        if not 1 <= max_pages <= 100:
            raise ValueError("max_pages must be between 1 and 100")
        if not 1 <= page_size <= 100:
            raise ValueError("page_size must be between 1 and 100")
        cursor = ""
        seen_cursors: set[str] = set()
        latest: dict[tuple[str, int], FinamNewsEvent] = {}
        for page_number in range(max_pages):
            payload = self.get_news_history(
                start, end, symbols=symbols, sources=sources,
                page_size=page_size, cursor=cursor,
            )
            events, next_cursor = normalize_news_page(payload)
            for event in events:
                key = (event.source, event.news_id)
                if key not in latest or event.version > latest[key].version:
                    latest[key] = event
            if not next_cursor:
                return tuple(sorted(
                    latest.values(),
                    key=lambda e: (e.published_at or datetime.min.replace(tzinfo=timezone.utc), -e.news_id),
                    reverse=True,
                ))
            if next_cursor in seen_cursors or next_cursor == cursor:
                raise FinamAPIError("Finam news history returned a repeated cursor")
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        partial = tuple(sorted(
            latest.values(),
            key=lambda e: (e.published_at or datetime.min.replace(tzinfo=timezone.utc), -e.news_id),
            reverse=True,
        ))
        raise FinamNewsPageLimitError(partial, max_pages)

    def get_account(self, account_id: str) -> BrokerAccountSnapshot:
        if not self._access_token:
            raise FinamAPIError("Authenticate before requesting account data")
        if not account_id or account_id.strip() != account_id:
            raise ValueError("A valid account ID is required")
        if account_id not in self._account_ids:
            raise FinamAPIError("Requested account ID is not authorized by the Finam session")
        payload = self._request("GET", f"/v1/accounts/{account_id}", token=self._access_token)
        if payload.get("account_id") != account_id:
            raise FinamAPIError("Finam account response ID does not match the requested account")
        positions = []
        for item in payload.get("positions", []):
            if not isinstance(item, dict) or not item.get("symbol"):
                raise FinamAPIError("Finam returned a malformed position")
            quantity = _decimal(item.get("quantity"))
            if quantity is None:
                raise FinamAPIError("Finam position has no quantity")
            positions.append(BrokerPosition(
                symbol=str(item["symbol"]), quantity=quantity,
                average_price=_decimal(item.get("average_price")),
                current_price=_decimal(item.get("current_price")),
            ))
        cash = []
        for item in payload.get("cash", []):
            if not isinstance(item, dict) or not item.get("currency_code"):
                raise FinamAPIError("Finam returned malformed cash data")
            units = Decimal(str(item.get("units", 0)))
            nanos = Decimal(str(item.get("nanos", 0))) / Decimal("1000000000")
            cash.append((str(item["currency_code"]), units + nanos))
        return BrokerAccountSnapshot(
            account_id=account_id,
            account_type=str(payload.get("type", "")),
            status=str(payload.get("status", "")),
            equity=_decimal(payload.get("equity")),
            unrealized_profit=_decimal(payload.get("unrealized_profit")),
            cash=tuple(cash), positions=tuple(positions),
        )

    def reconciliation_get(self, method, account, symbol, start, end, reserve, settle):
        """Already authenticated session. One bounded GET, no automatic pagination."""
        try:
            if (self._base_url != DEFAULT_BASE_URL or not self._readonly or not self._access_token
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", account)
                    or self._account_ids.count(account) != 1
                    or not re.fullmatch(r"[A-Z0-9]{1,12}@MISX", symbol)
                    or start.utcoffset() is None or end.utcoffset() is None
                    or not 0 < (end-start).total_seconds() <= 86400):
                raise ValueError
            base = "/v1/accounts/" + account
            path, params = {
                "GetAccount": (base, {}),
                "GetOrders": (base + "/orders", {}),
                "Trades": (base + "/trades", {"limit": 100,
                    "interval.start_time": start.astimezone(timezone.utc).isoformat(),
                    "interval.end_time": end.astimezone(timezone.utc).isoformat()}),
                "GetAssetParams": (f"/v1/assets/{symbol}/params", {"account_id": account}),
                "LastQuote": (f"/v1/instruments/{symbol}/quotes/latest", {}),
            }[method]
            attempt = reserve(method)
            if not attempt:
                raise ValueError
            outcome = "unknown"
            try:
                with self._http.request("GET", DEFAULT_BASE_URL + path, params=params,
                        headers={"Authorization": "Bearer " + self._access_token},
                        timeout=(3, 5), allow_redirects=False, verify=True, stream=True) as response:
                    if response.status_code != 200:
                        outcome = "429" if response.status_code == 429 else "failed"
                        raise ValueError
                    data = bytearray()
                    for block in response.iter_content(16384):
                        data.extend(block)
                        if len(data) > 524288:
                            raise ValueError
                    outcome = "ok"
                    return bytes(data)
            finally:
                settle(attempt, outcome)
        except Exception:
            pass
        raise FinamAPIError("Reconciliation read blocked")
