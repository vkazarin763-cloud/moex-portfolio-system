"""Read-only account-specific trading-lot audit. No order or balance endpoints.

Public CI output deliberately omits account identifiers, margin, balances and
individual permission values. A lot-size match does not establish book units.
"""
import json
import os
import sys
from urllib.parse import quote
from arbitrage.finam_probe import request
from arbitrage.live_basis import PAIRS


def parse_params(symbol, payload):
    if payload.get("symbol") != symbol:
        raise ValueError("symbol mismatch")
    raw = payload.get("trade_lot_size", payload.get("tradeLotSize"))
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal():
        raise ValueError("invalid trade lot")
    lot = int(raw)
    if lot <= 0:
        raise ValueError("trade lot unavailable")
    tradable = payload.get("is_tradable", payload.get("isTradable"))
    if type(tradable) is not bool:
        raise ValueError("tradability unknown")
    for side in ("longable", "shortable"):
        val = payload.get(side)
        if not isinstance(val, dict) or not isinstance(val.get("value"), str):
            raise ValueError("direction availability unknown")
    return lot


def main():
    try:
        secret = os.environ["FINAM_SECRET"]
        auth, _ = request("/v1/sessions", secret=secret)
        token = auth["token"]
        details, _ = request("/v1/sessions/details", token=token)
        ids = details.get("account_ids", details.get("accountIds"))
        if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str) or not ids[0]:
            raise ValueError("single account required")
        account = quote(ids[0], safe="")
        failed = 0
        symbols = sorted({s for p in PAIRS for s in (p.left, p.right)})
        for symbol in symbols:
            try:
                payload, elapsed = request("/v1/assets/" + quote(symbol, safe="@") +
                    "/params?account_id=" + account, token=token)
                lot = parse_params(symbol, payload)
                print(json.dumps({"trade_spec": symbol, "trade_lot_size": lot,
                    "direction_fields_present": True, "request_ms": elapsed,
                    "book_units_verified": False}))
            except Exception as exc:
                failed += 1
                print(json.dumps({"trade_spec": symbol, "error": type(exc).__name__,
                    "http_status": getattr(exc, "code", None)}))
        print(json.dumps({"trade_specs_ok": len(symbols)-failed, "total": len(symbols)}))
        return int(bool(failed))
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
