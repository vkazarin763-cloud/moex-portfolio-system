"""Atomic persistence for the research-only virtual short ledger via Supabase REST.

Requires server-side SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY. Never use this
client from browser code or expose its credential in logs.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol
import requests

from portfolio_engine.virtual_short_ledger import ShortTrade


class HttpSession(Protocol):
    def get(self, url: str, *, headers: dict, timeout: int): ...
    def post(self, url: str, *, json: dict, headers: dict, timeout: int): ...


@dataclass(frozen=True)
class SupabaseShortTradeStore:
    base_url: str
    service_role_key: str
    session: HttpSession
    timeout_seconds: int = 15

    @classmethod
    def from_env(cls, *, session: HttpSession | None = None) -> "SupabaseShortTradeStore":
        base_url = os.environ.get("SUPABASE_URL", "").rstrip("/")
        key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
        if not base_url.startswith("https://") or not key:
            raise RuntimeError("SUPABASE_URL and server-side SUPABASE_SERVICE_ROLE_KEY are required")
        return cls(base_url, key, session or requests.Session())

    def _headers(self, *, prefer: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": self.service_role_key,
            "Content-Type": "application/json",
        }
        # Current sb_secret_* keys are not JWTs and must not be sent as Bearer.
        # Keep Bearer compatibility for legacy JWT-based service_role keys.
        if not self.service_role_key.startswith("sb_secret_"):
            headers["Authorization"] = f"Bearer {self.service_role_key}"
        if prefer:
            headers["Prefer"] = prefer
        return headers

    @staticmethod
    def _check(response) -> None:
        if response.status_code < 200 or response.status_code >= 300:
            raise RuntimeError(f"Supabase request failed: HTTP {response.status_code}: {response.text[:500]}")

    def fetch_open_trades(self) -> list[dict]:
        url = (f"{self.base_url}/rest/v1/ls_virtual_short_trades"
               "?state=eq.OPEN&select=trade_id,instrument,entry_price,quantity,open_fee")
        response = self.session.get(url, headers=self._headers(), timeout=self.timeout_seconds)
        self._check(response)
        rows = response.json()
        if not isinstance(rows, list):
            raise RuntimeError("Supabase returned an unexpected open-trades response")
        return rows

    def record_mark(self, *, trade_id: str, instrument: str, observed_at,
                    mark_price, quantity: int, gross_pnl, open_fee,
                    estimated_close_fee, net_pnl, source: str) -> bool:
        payload = {
            "trade_id": trade_id, "instrument": instrument,
            "observed_at": observed_at.isoformat(), "mark_price": str(mark_price),
            "quantity": quantity, "gross_pnl": str(gross_pnl),
            "open_fee": str(open_fee), "estimated_close_fee": str(estimated_close_fee),
            "net_pnl": str(net_pnl), "source": source,
        }
        url = f"{self.base_url}/rest/v1/ls_virtual_short_marks?on_conflict=trade_id,observed_at"
        response = self.session.post(url, json=payload,
            headers=self._headers(prefer="resolution=ignore-duplicates,return=representation"),
            timeout=self.timeout_seconds)
        self._check(response)
        rows = response.json() if response.text.strip() else []
        if not isinstance(rows, list):
            raise RuntimeError("Supabase returned an unexpected mark insert response")
        return len(rows) == 1

    def save_if_new(self, trade: ShortTrade, *, evidence_keys: tuple[str, ...] = ()):
        if not trade.thesis_id:
            raise ValueError("a non-empty thesis_id is required for idempotent persistence")
        payload = {
            "trade_id": trade.trade_id,
            "instrument": trade.instrument,
            "thesis_id": trade.thesis_id,
            "cycle_key": trade.thesis_id,
            "evidence_keys": list(evidence_keys),
            "opened_at": trade.opened_at.isoformat(),
            "entry_price": str(trade.entry_price),
            "quantity": trade.quantity,
            "lot_size": trade.lot_size,
            "open_fee": str(trade.open_fee),
            "state": trade.state.value,
            "closed_at": trade.closed_at.isoformat() if trade.closed_at else None,
            "exit_price": str(trade.exit_price) if trade.exit_price is not None else None,
            "close_fee": str(trade.close_fee),
            "gross_pnl": str(trade.gross_pnl) if trade.gross_pnl is not None else None,
            "net_pnl": str(trade.net_pnl) if trade.net_pnl is not None else None,
            "note": trade.note,
        }
        url = f"{self.base_url}/rest/v1/ls_virtual_short_trades?on_conflict=cycle_key"
        response = self.session.post(url, json=payload,
            headers=self._headers(prefer="resolution=ignore-duplicates,return=representation"),
            timeout=self.timeout_seconds)
        self._check(response)
        rows = response.json() if response.text.strip() else []
        if not isinstance(rows, list):
            raise RuntimeError("Supabase returned an unexpected insert response")
        return len(rows) == 1
