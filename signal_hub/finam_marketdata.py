from __future__ import annotations

import os
from datetime import datetime, timezone
from time import perf_counter
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class FinamMarketData:
    TICKER_ALIASES = {"ALROSA": "ALRS", "LUKOIL": "LKOH", "SBRF": "SBER"}

    """Read-only Finam Trade API client. No account/order endpoints are implemented."""

    BASE_URL = "https://api.finam.ru"

    def __init__(self, secret: str | None = None, session: requests.Session | None = None):
        self.secret = secret or os.getenv("FINAM_API_SECRET")
        if not self.secret:
            raise RuntimeError("FINAM_API_SECRET is not configured")
        self.session = session or requests.Session()
        if session is None:
            retry = Retry(
                total=4,
                connect=3,
                read=2,
                status=4,
                backoff_factor=0.6,
                status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods=frozenset({"GET"}),
                respect_retry_after_header=True,
                raise_on_status=False,
            )
            adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=8)
            self.session.mount("https://", adapter)
        self.token: str | None = None
        self.account_id: str | None = os.getenv("FINAM_ACCOUNT_ID")
        self._assets_by_ticker: dict[str, str] | None = None
        self._assets_metadata: list[dict] | None = None

    def authenticate(self) -> None:
        response = self.session.post(
            f"{self.BASE_URL}/v1/sessions",
            json={"secret": self.secret},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        self.token = payload.get("token")
        if not self.token:
            raise RuntimeError("Finam auth response did not contain a token")

    def _headers(self) -> dict[str, str]:
        if not self.token:
            self.authenticate()
        return {"Authorization": f"Bearer {self.token}"}

    def _load_assets(self) -> None:
        """Load Finam's active instrument directory once per run.

        Never guess a market ticker: only quote symbols returned by Finam itself.
        """
        headers = self._headers()
        # Use the paginated AllAssets endpoint with only_active=true.
        # /v1/assets can return a much larger catalogue including expired or
        # otherwise inactive contracts; querying every one causes thousands
        # of unnecessary quote requests and can exceed the Actions time limit.
        assets: list[dict] = []
        cursor = "0"
        seen_cursors: set[str] = set()
        page_count = 0
        page_timings: list[dict] = []
        catalogue_started = perf_counter()
        while cursor:
            if cursor in seen_cursors:
                raise RuntimeError("Finam all-assets pagination returned a repeated cursor")
            seen_cursors.add(cursor)
            url = f"{self.BASE_URL}/v1/assets/all?cursor={quote(cursor)}&only_active=true"
            page_started = perf_counter()
            response = self.session.get(url, headers=headers, timeout=30)
            request_seconds = round(perf_counter() - page_started, 4)
            response.raise_for_status()
            parse_started = perf_counter()
            page = response.json()
            parse_seconds = round(perf_counter() - parse_started, 4)
            page_assets = page.get("assets", [])
            if not isinstance(page_assets, list):
                raise ValueError("Finam all-assets response has no assets list")
            assets.extend(item for item in page_assets if isinstance(item, dict))
            page_count += 1
            page_timings.append({
                "page": page_count,
                "request_seconds": request_seconds,
                "response_elapsed_seconds": (
                    round(response.elapsed.total_seconds(), 4)
                    if getattr(response, "elapsed", None) is not None else None
                ),
                "json_parse_seconds": parse_seconds,
                "assets_returned": len(page_assets),
                "content_length_bytes": (
                    int(response.headers.get("Content-Length"))
                    if str(getattr(response, "headers", {}).get("Content-Length", "")).isdigit() else None
                ),
                "has_next_cursor": bool(page.get("next_cursor")),
            })
            next_cursor = page.get("next_cursor")
            cursor = str(next_cursor) if next_cursor not in (None, "", "0") else ""
        self._assets_load_diagnostics = {
            "endpoint": "/v1/assets/all",
            "only_active": True,
            "pages": page_count,
            "assets_returned": len(assets),
            "total_elapsed_seconds": round(perf_counter() - catalogue_started, 4),
            "pages_detail": page_timings,
        }
        index: dict[str, str] = {}
        self._assets_metadata = [a for a in assets if not a.get("is_archived") and a.get("is_active") is not False]
        for asset in assets:
            if not isinstance(asset, dict) or asset.get("is_archived"):
                continue
            symbol = asset.get("symbol")
            ticker = asset.get("ticker")
            mic = str(asset.get("mic") or "").upper()
            # Some Finam catalog records expose a bare symbol (e.g. SVZ6)
            # alongside ticker + MIC. Always build the qualified symbol from
            # those fields instead of indexing the bare ticker as if it were
            # already a complete instrument identifier.
            if ticker and mic and (not symbol or "@" not in str(symbol)):
                symbol = f"{ticker}@{mic}"
            if not symbol:
                continue
            symbol = str(symbol).upper()
            if ticker and mic:
                index[f"{str(ticker).upper()}@{mic}"] = symbol
                if mic == "MISX":
                    index[str(ticker).upper()] = symbol
            # Finam sometimes exposes the exchange contract name separately
            # from its ticker (e.g. BR-1.27 -> BRF7, SILV-12.26 -> SVZ6).
            # Index the exact name only within the same derivatives MIC.
            name = asset.get("name")
            asset_type = str(asset.get("type") or "").lower()
            if name and mic in {"RTSX", "RUSX"} and (
                "future" in asset_type or asset.get("future_details")
            ):
                index[f"{str(name).upper()}@{mic}"] = symbol
            index[symbol] = symbol
        self._assets_by_ticker = index

    def resolve_symbol(self, instrument: str) -> str:
        if self._assets_by_ticker is None:
            self._load_assets()
        raw = instrument.strip().upper()
        ticker, separator, mic = raw.partition("@")
        ticker = self.TICKER_ALIASES.get(ticker, ticker)
        if separator:
            # Keep explicit MICs exact, except for verified legacy MOEX futures:
            # Finam's active derivatives catalog uses RTSX rather than FORTS.
            # Substitute only when the exact same contract ticker exists on RTSX.
            symbol = self._assets_by_ticker.get(f"{ticker}@{mic}")
            if not symbol and mic == "FORTS":
                symbol = self._assets_by_ticker.get(f"{ticker}@RTSX")
        else:
            symbol = self._assets_by_ticker.get(f"{ticker}@MISX") or self._assets_by_ticker.get(ticker)
        if not symbol:
            raise LookupError(
                f"{instrument} is not present in Finam's active instrument directory"
            )
        return symbol

    def _ensure_account_id(self) -> str:
        """Resolve the first account explicitly exposed by the read-only session token."""
        if self.account_id:
            return self.account_id
        response = self.session.post(
            f"{self.BASE_URL}/v1/sessions/details",
            json={"token": self._headers()["Authorization"].removeprefix("Bearer ")},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        account_ids = payload.get("account_ids", []) if isinstance(payload, dict) else []
        if not isinstance(account_ids, list) or not account_ids or not account_ids[0]:
            raise RuntimeError("Finam session token has no accessible account_ids for GetAsset metadata")
        self.account_id = str(account_ids[0])
        return self.account_id

    def asset_details(self, symbol: str) -> dict:
        """Fetch authoritative metadata for one verified instrument symbol."""
        resolved = self.resolve_symbol(symbol)
        # Finam GetAsset requires account_id as a query parameter even though
        # other market-data endpoints do not. Resolve it from session/details;
        # this endpoint is read-only and no order/account mutation is performed.
        account_id = self._ensure_account_id()
        # Encode the full symbol as one path segment. Some API gateways reject
        # a literal '@' in a templated path even though the decoded value is valid.
        response = self.session.get(
            f"{self.BASE_URL}/v1/assets/{quote(resolved, safe='')}",
            headers=self._headers(),
            params={"account_id": account_id},
            timeout=20,
        )
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            # Preserve the API's 400 response body: Finam documents that this
            # endpoint returns 400 for an invalid symbol/account, and the body
            # is needed to distinguish routing from instrument validation.
            body = str(getattr(response, "text", "") or "")[:500]
            if body:
                raise requests.HTTPError(
                    f"{exc}; Finam response: {body}", response=response
                ) from exc
            raise
        payload = response.json()
        if not isinstance(payload, dict) or not payload:
            raise ValueError(f"Finam asset details for {resolved} are empty")
        return payload

    def options_chain(self, underlying_symbol: str, root: str | None = None,
                     expiration_date: dict | None = None) -> list[dict]:
        """Return the active option chain for a verified underlying symbol.

        The endpoint is read-only. Contract symbols and strikes are taken from
        Finam's chain response; this client never constructs option tickers.
        """
        resolved = self.resolve_symbol(underlying_symbol)
        params = {}
        if root:
            params["root"] = root
        if expiration_date:
            for key in ("year", "month", "day"):
                if key in expiration_date and expiration_date[key] is not None:
                    params[f"expiration_date.{key}"] = int(expiration_date[key])
        response = self.session.get(
            f"{self.BASE_URL}/v1/assets/{quote(resolved, safe='@')}/options",
            headers=self._headers(), params=params or None, timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        options = payload.get("options", [])
        if not isinstance(options, list):
            raise ValueError(f"Finam options chain for {resolved} has no options list")
        result = []
        for item in options:
            if not isinstance(item, dict) or not item.get("symbol"):
                continue
            result.append({**item, "underlying_symbol": resolved})
        return result

    def historical_bars(self, symbol: str, timeframe: str, start_time: datetime,
                        end_time: datetime) -> list[dict]:
        """Fetch read-only OHLC bars from the official Finam Trade REST API.

        Finam documents H1 history for up to 30 days and D1 for up to 365 days.
        The caller is responsible for excluding unfinished candles.
        """
        allowed = {"TIME_FRAME_H1", "TIME_FRAME_D"}
        if timeframe not in allowed:
            raise ValueError(f"Unsupported confirmation timeframe: {timeframe}")
        if start_time.tzinfo is None or end_time.tzinfo is None:
            raise ValueError("Historical bar interval must be timezone-aware")
        if start_time >= end_time:
            raise ValueError("Historical bar interval start must precede end")
        resolved = self.resolve_symbol(symbol)
        response = self.session.get(
            f"{self.BASE_URL}/v1/instruments/{quote(resolved, safe='@')}/bars",
            headers=self._headers(),
            params={
                "timeframe": timeframe,
                "interval.start_time": start_time.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "interval.end_time": end_time.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            },
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        bars = payload.get("bars", [])
        if not isinstance(bars, list):
            raise ValueError(f"Finam bars response for {resolved} has no bars list")
        return bars

    def latest_quote(self, symbol: str) -> dict:
        resolved = self.resolve_symbol(symbol)
        response = self.session.get(
            f"{self.BASE_URL}/v1/instruments/{quote(resolved, safe='@')}/quotes/latest",
            headers=self._headers(),
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        quote_data = payload.get("quote", {})
        last = quote_data.get("last", {})
        price = last.get("value") if isinstance(last, dict) else last
        timestamp = quote_data.get("timestamp")
        if price in (None, "") or not timestamp:
            raise ValueError(f"Finam quote for {resolved} has no last price or timestamp")
        value = float(price)
        if value <= 0:
            raise ValueError(f"Finam returned invalid price for {resolved}: {value}")
        parsed = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        def number(name):
            item = quote_data.get(name)
            raw = item.get("value") if isinstance(item, dict) else item
            try:
                return float(raw) if raw not in (None, "") else None
            except (TypeError, ValueError):
                return None

        return {
            "instrument": resolved,
            "price": value,
            "bid": number("bid"),
            "ask": number("ask"),
            "observed_at": parsed.isoformat(),
            "source": "Finam Trade API",
            "open_interest": number("open_interest"),
            "implied_volatility": number("implied_volatility"),
            "theoretical_price": number("theoretical_price"),
            "delta": number("delta"),
            "gamma": number("gamma"),
            "theta": number("theta"),
            "vega": number("vega"),
            "rho": number("rho"),
        }
