from __future__ import annotations

import os
from datetime import datetime, timezone
from urllib.parse import quote

import requests


class FinamMarketData:
    """Read-only Finam Trade API client. No account/order endpoints are implemented."""

    BASE_URL = "https://api.finam.ru"

    def __init__(self, secret: str | None = None, session: requests.Session | None = None):
        self.secret = secret or os.getenv("FINAM_API_SECRET")
        if not self.secret:
            raise RuntimeError("FINAM_API_SECRET is not configured")
        self.session = session or requests.Session()
        self.token: str | None = None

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

    def latest_quote(self, symbol: str) -> dict:
        if not self.token:
            self.authenticate()
        response = self.session.get(
            f"{self.BASE_URL}/v1/instruments/{quote(symbol, safe='@')}/quotes/latest",
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        quote_data = payload.get("quote", {})
        last = quote_data.get("last", {})
        price = last.get("value") if isinstance(last, dict) else last
        timestamp = quote_data.get("timestamp")
        if price in (None, "") or not timestamp:
            raise ValueError(f"Finam quote for {symbol} has no last price or timestamp")
        value = float(price)
        if value <= 0:
            raise ValueError(f"Finam returned invalid price for {symbol}: {value}")
        parsed = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return {"instrument": symbol, "price": value, "observed_at": parsed.isoformat(),
                "source": "Finam Trade API"}
