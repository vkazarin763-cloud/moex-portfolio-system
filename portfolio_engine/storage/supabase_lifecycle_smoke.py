"""Ephemeral end-to-end REST smoke test for the Supabase virtual short journal.

Creates one synthetic row, verifies trade and mark idempotency, closes it,
checks the persisted state, then removes all test rows in a finally block.
Never uses broker credentials or submits real orders.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


BASE = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
if not BASE.startswith("https://") or not KEY.startswith(("sb_secret_", "eyJ")):
    raise SystemExit("A valid server-side Supabase URL and secret/service-role key are required")

def request(method: str, table: str, query: dict, payload=None, prefer=None):
    url = f"{BASE}/rest/v1/{table}?{urlencode(query, doseq=True)}"
    headers = {"apikey": KEY, "Accept": "application/json", "Content-Type": "application/json"}
    if not KEY.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {KEY}"
    if prefer:
        headers["Prefer"] = prefer
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=20) as response:
            raw = response.read().decode()
            return response.status, json.loads(raw) if raw else []
    except HTTPError as exc:
        # Never print request headers, URL query values, or credential material.
        body = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(body)
            code = detail.get("code", "unknown") if isinstance(detail, dict) else "unknown"
            message = str(detail.get("message", "request failed"))[:160] if isinstance(detail, dict) else "request failed"
        except Exception:
            code, message = "unknown", "response was not JSON"
        raise RuntimeError(f"Supabase {table} {method} failed: HTTP {exc.code}, code={code}, message={message}") from None
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Supabase {table} {method} connection failed: {type(exc).__name__}") from None


trade_id = str(uuid.uuid4())
duplicate_trade_id = str(uuid.uuid4())
cycle_key = f"smoke-test:{uuid.uuid4()}"
observed_at = datetime.now(timezone.utc).isoformat()
created_trade = False
created_mark = False

trade = {
    "trade_id": trade_id,
    "instrument": "SMOKE_TEST",
    "thesis_id": cycle_key,
    "cycle_key": cycle_key,
    "evidence_keys": ["automated-supabase-lifecycle-smoke"],
    "opened_at": observed_at,
    "entry_price": "100",
    "quantity": 1,
    "lot_size": 1,
    "open_fee": "0.28",
    "state": "OPEN",
    "note": "temporary automated integration test",
}
mark = {
    "trade_id": trade_id,
    "instrument": "SMOKE_TEST",
    "observed_at": observed_at,
    "mark_price": "95",
    "quantity": 1,
    "gross_pnl": "5",
    "open_fee": "0.28",
    "estimated_close_fee": "0",
    "net_pnl": "4.72",
    "source": "AUTOMATED_SMOKE_TEST",
}
try:
    status, rows = request("POST", "ls_virtual_short_trades",
        {"on_conflict": "cycle_key"},
        trade, "resolution=ignore-duplicates,return=representation")
    if status not in (200, 201) or len(rows) != 1:
        raise RuntimeError("Initial virtual trade insert was not confirmed")
    created_trade = True
    print("PASS: synthetic virtual trade created")

    duplicate = dict(trade, trade_id=duplicate_trade_id)
    _, duplicate_rows = request("POST", "ls_virtual_short_trades",
        {"on_conflict": "cycle_key"},
        duplicate, "resolution=ignore-duplicates,return=representation")
    if duplicate_rows:
        raise RuntimeError("Duplicate cycle key created a second trade")
    print("PASS: repeated trade cycle ignored without duplicate")

    _, mark_rows = request("POST", "ls_virtual_short_marks",
        {"on_conflict": "trade_id,observed_at"},
        mark, "resolution=ignore-duplicates,return=representation")
    if len(mark_rows) != 1:
        raise RuntimeError("Initial mark insert was not confirmed")
    created_mark = True
    print("PASS: mark-to-market snapshot created")

    _, duplicate_mark_rows = request("POST", "ls_virtual_short_marks",
        {"on_conflict": "trade_id,observed_at"},
        mark, "resolution=ignore-duplicates,return=representation")
    if duplicate_mark_rows:
        raise RuntimeError("Duplicate mark timestamp created a second mark")
    print("PASS: repeated mark timestamp ignored")

    closed_at = datetime.now(timezone.utc).isoformat()
    close_payload = {
        "state": "CLOSED", "closed_at": closed_at, "exit_price": "90",
        "close_fee": "0", "gross_pnl": "10", "net_pnl": "9.72",
        "note": "temporary automated integration test; closed",
    }
    _, updated = request("PATCH", "ls_virtual_short_trades",
        {"trade_id": f"eq.{trade_id}", "state": "eq.OPEN"},
        close_payload, "return=representation")
    if len(updated) != 1:
        raise RuntimeError("Open trade was not transitioned to CLOSED")
    print("PASS: virtual trade closed")

    _, verified = request("GET", "ls_virtual_short_trades",
        {"trade_id": f"eq.{trade_id}", "select": "trade_id,state,exit_price,net_pnl"})
    if len(verified) != 1 or verified[0].get("state") != "CLOSED":
        raise RuntimeError("Closed trade state did not persist")
    print("PASS: closed state read back and verified")
finally:
    # Remove test artefacts even if any assertion above fails.
    try:
        request("DELETE", "ls_virtual_short_marks", {"trade_id": f"eq.{trade_id}"})
        request("DELETE", "ls_virtual_short_trades", {"trade_id": f"eq.{trade_id}"})
        print("CLEANUP: synthetic trade and mark removed")
    except Exception as cleanup_error:
        print(f"CLEANUP WARNING: {cleanup_error}")
        raise

print("Supabase virtual-trade lifecycle smoke test passed; no test rows remain.")
