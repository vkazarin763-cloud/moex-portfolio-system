"""Bounded read-only REST diagnostic. Never prints tokens or account data.

Run: FINAM_SECRET=... python -m arbitrage.finam_probe SBER@MISX
Set secrets through the environment/secret manager, not the command history.
This probe deliberately reports raw units, not normalized trading lots.
"""
import argparse
import json
import os
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, build_opener, HTTPRedirectHandler

BASE = "https://api.finam.ru"
SYMBOL = re.compile(r"[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+\Z")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http_endpoint_class(path):
    """Fixed labels only; never export URL, cursor, or account identifier."""
    if path == "/v1/sessions":
        return "auth"
    if path == "/v1/sessions/details":
        return "session_details"
    if path.startswith("/v1/assets/all?"):
        return "catalog"
    if path.startswith("/v1/assets/"):
        return "asset_params" if "/params?" in path else "asset_spec"
    if path.startswith("/v1/instruments/") and path.endswith("/orderbook"):
        return "orderbook"
    return "unknown"


def http_diagnostic(exc):
    """Only numeric HTTP status, known endpoint category and bounded backoff.

    Retrying is read-only and bounded by the surrounding session deadline.
    Only delta-seconds Retry-After is accepted; never export header contents.
    The maximum session is 86400 seconds, so longer waits exhaust the session.
    """
    code = int(exc.code)
    endpoint = getattr(exc, "market_endpoint_class", "unknown")
    if endpoint not in ("auth", "session_details", "catalog", "asset_spec",
                        "asset_params", "orderbook"):
        endpoint = "unknown"
    if code in (401, 403):
        category, floor = "auth_or_permission", 120
    elif code == 429:
        category, floor = "rate_limited", 60
    elif 500 <= code <= 599:
        category, floor = "upstream_server", 30
    else:
        category, floor = "other_http", 30
    if code in (429, 503) and exc.headers is not None:
        retry = exc.headers.get("Retry-After")
        if isinstance(retry, str) and re.fullmatch(r"[0-9]+", retry.strip()):
            raw = retry.strip().lstrip("0") or "0"
            seconds = 86400 if len(raw) > 5 else min(86400, int(raw))
            floor = max(floor, seconds)
    return dict(http_status=code, http_stage=endpoint, http_category=category,
                http_retry_floor_seconds=floor)


def request(path, *, token=None, secret=None):
    if secret is not None:
        if path != "/v1/sessions" or token is not None:
            raise ValueError("invalid auth request")
        data = json.dumps({"secret": secret}).encode()
        headers = {"Content-Type": "application/json"}
    elif path == "/v1/sessions/details" and token:
        data = json.dumps({"token": token}).encode()
        headers = {"Content-Type": "application/json"}
    else:
        if not token or not (re.fullmatch(r"/v1/assets/all\?only_active=true(?:&cursor=[0-9]+)?", path) or
                             re.fullmatch(r"/v1/assets/[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+(?:/params)?\?account_id=[A-Za-z0-9_.%-]+", path) or
                             path.startswith("/v1/instruments/") and path.endswith("/orderbook")):
            raise ValueError("endpoint is not allowed")
        data = None
        headers = {"Authorization": "Bearer " + token}
    req = Request(BASE + path, data=data, headers=headers,
                  method="POST" if data is not None else "GET")
    started = time.monotonic()
    try:
        with build_opener(NoRedirect()).open(req, timeout=15) as response:
            payload = json.loads(response.read(20_000_001))
    except HTTPError as exc:
        exc.market_endpoint_class = http_endpoint_class(path)
        raise
    return payload, round((time.monotonic() - started) * 1000)


def probe(symbols, secret):
    auth, auth_ms = request("/v1/sessions", secret=secret)
    token = auth.get("token")
    if not isinstance(token, str) or not token:
        raise ValueError("missing access token")
    print(json.dumps({"auth": "OK", "auth_ms": auth_ms}))
    failed = False
    try:
        from collections import Counter
        cursor = 0
        seen = set()
        assets_by_symbol = {}
        for page in range(1, 101):
            path = "/v1/assets/all?only_active=true"
            if cursor:
                path += "&cursor=" + str(cursor)
            catalog, catalog_ms = request(path, token=token)
            assets = catalog["assets"]
            if not isinstance(assets, list):
                raise ValueError("unexpected asset list")
            for asset in assets:
                symbol = asset.get("symbol")
                if isinstance(symbol, str):
                    assets_by_symbol[symbol] = asset
            cursor = int(catalog.get("next_cursor", catalog.get("nextCursor", 0)))
            print(json.dumps({"catalog_page": page, "catalog_count": len(assets),
                              "catalog_ms": catalog_ms, "has_next": bool(cursor)}))
            if not cursor:
                break
            if cursor < 0 or cursor in seen:
                raise ValueError("invalid catalog cursor")
            seen.add(cursor)
        else:
            print(json.dumps({"catalog_truncated": True}))
            failed = True
        types = Counter((str(a.get("mic", "")), str(a.get("type", "")))
                        for a in assets_by_symbol.values())
        print(json.dumps({"catalog_total": len(assets_by_symbol),
                          "types": [[m, t, n] for (m,t),n in sorted(types.items())]}))
        candidates = [a for a in assets_by_symbol.values()
                      if a.get("mic") in ("MISX", "RTSX") and
                      re.search(r"future|фьючерс", str(a.get("type", "")), re.I)]
        print(json.dumps({"spread_count": sum(a.get("mic") == "RTSX" and a.get("type") == "SPREADS" for a in assets_by_symbol.values())}))
        selected = [a for a in candidates if re.search(r"сбер|газпром|лукойл|роснефт|sber|gazp|lkoh|rosn", str(a.get("name", "")), re.I)]
        print(json.dumps({"candidate_contracts": [{"symbol": a["symbol"], "name": a.get("name")} for a in selected[:80]]}, ensure_ascii=False))
        print(json.dumps({"futures_count": len(candidates),
                          "sample_symbols": sorted(a["symbol"] for a in candidates)[:20]}))
    except (HTTPError, URLError, ValueError, KeyError, TypeError, OSError) as exc:
        print(json.dumps({"stage": "catalog", "error": type(exc).__name__,
                          "http_status": getattr(exc, "code", None)}))
        failed = True
    account_id = None
    try:
        details, _ = request("/v1/sessions/details", token=token)
        ids = details.get("account_ids", details.get("accountIds", []))
        if not isinstance(ids, list):
            raise ValueError("unexpected account list")
        print(json.dumps({"account_count": len(ids)}))
        if len(ids) == 1 and isinstance(ids[0], str) and ids[0]:
            account_id = ids[0]
        else:
            failed = True
    except (HTTPError, URLError, ValueError, KeyError, TypeError, OSError) as exc:
        print(json.dumps({"stage": "session_details", "error": type(exc).__name__,
                          "http_status": getattr(exc, "code", None)}))
        failed = True
    for symbol in ("SBER@MISX", "GAZP@MISX", "LKOH@MISX", "ROSN@MISX",
                   "SBERF@RTSX", "GAZPF@RTSX", "LKH7@RTSX", "LKM7@RTSX",
                   "RNH7@RTSX", "RNM7@RTSX"):
        try:
            if not account_id:
                break
            spec, elapsed = request("/v1/assets/" + quote(symbol, safe="@") + "?account_id=" + quote(account_id, safe=""), token=token)
            fields = ("ticker", "mic", "type", "lot_size", "lotSize", "min_step", "minStep",
                      "decimals", "price_cost", "priceCost", "quote_currency", "quoteCurrency",
                      "future_details", "futureDetails", "expiration_date", "expirationDate")
            print(json.dumps({"spec_symbol": symbol, "request_ms": elapsed,
                              "spec": {k: spec[k] for k in fields if k in spec}}))
        except (HTTPError, URLError, ValueError, KeyError, TypeError, OSError) as exc:
            print(json.dumps({"spec_symbol": symbol, "error": type(exc).__name__,
                              "http_status": getattr(exc, "code", None)}))
            failed = True
    for symbol in symbols:
        try:
            payload, elapsed = request(
                "/v1/instruments/" + quote(symbol, safe="@") + "/orderbook",
                token=token)
            if payload["symbol"] != symbol:
                raise ValueError("symbol mismatch")
            rows = payload["orderbook"]["rows"]
            if not isinstance(rows, list):
                raise ValueError("unexpected rows")
            bids = [r for r in rows if "buy_size" in r]
            asks = [r for r in rows if "sell_size" in r]
            stamps = [r.get("timestamp") for r in rows if r.get("timestamp")]
            print(json.dumps({"symbol": symbol, "request_ms": elapsed,
                              "rows": len(rows), "bid_rows": len(bids),
                              "ask_rows": len(asks),
                              "rows_with_timestamp": len(stamps),
                              "status": "TWO_SIDED" if bids and asks else "NOT_TWO_SIDED"}))
            failed |= not bool(bids and asks)
        except (HTTPError, URLError, ValueError, KeyError, TypeError, OSError) as exc:
            print(json.dumps({"symbol": symbol, "error": type(exc).__name__,
                              "http_status": getattr(exc, "code", None)}))
            failed = True
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbols", nargs="+")
    args = parser.parse_args()
    if len(args.symbols) > 10 or any(not SYMBOL.fullmatch(s) for s in args.symbols):
        parser.error("provide 1–10 ticker@mic symbols")
    secret = os.environ.get("FINAM_SECRET")
    if not secret:
        print("FINAM_SECRET is not configured", file=sys.stderr)
        return 2
    try:
        return probe(list(dict.fromkeys(args.symbols)), secret)
    except (HTTPError, URLError, ValueError, KeyError, TypeError, OSError) as exc:
        # Never output the exception body, request headers, or response data.
        print(json.dumps({"error": type(exc).__name__,
                          "http_status": getattr(exc, "code", None)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
