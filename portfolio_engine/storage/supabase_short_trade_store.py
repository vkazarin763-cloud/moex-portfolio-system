"""Atomic persistence for the research-only virtual short ledger via Supabase REST.

Requires server-side SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY. Never use this
client from browser code or expose its credential in logs.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote

import requests

from portfolio_engine.virtual_short_ledger import ShortTrade


class HttpResponse(Protocol):
    status_code: int
    text: str
    def json(self): ...


class HttpSession(Protocol):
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

    def save_if_new(self, trade: ShortTrade, *, evidence_keys: tuple[str, ...] = ()) -> bool:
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
        headers = {
            "apikey": self.service_role_key,
            "Authorization": f"Bearer {self.service_role_key}",
            "Content-Type": "application/json",
            "Prefer": "resolution=ignore-duplicates,return=representation",
        }
        response = self.session.post(url, json=payload, headers=headers,
                                     timeout=self.timeout_seconds)
        if response.status_code < 200 or response.status_code >= 300:
            raise RuntimeError(f"Supabase trade insert failed: HTTP {response.status_code}: {response.text[:500]}")
        rows = response.json() if response.text.strip() else []
        if not isinstance(rows, list):
            raise RuntimeError("Supabase returned an unexpected insert response")
        return len(rows) == 1
