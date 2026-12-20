"""Bounded read-only WebSocket order book diagnostic.

Install websockets>=14,<17 in the runtime environment before use.
The probe reports message shapes and counts, never credentials or raw payloads.
It does not interpret source quantity units or emit trading signals.
"""
import argparse
import asyncio
import json
import os
import sys
import time

from arbitrage.finam_probe import SYMBOL, request

URL = "wss://api.finam.ru/ws"


async def observe(symbols, seconds, token):
    from websockets.asyncio.client import connect

    counts = {"data": 0, "events": 0, "errors": 0, "snapshots": 0,
              "deltas": 0, "rows": 0}
    seen = set()
    snapshot_symbols = set()
    shapes = set()
    envelopes = set()
    payload_types = set()
    started = time.monotonic()
    async with connect(URL, open_timeout=10, close_timeout=3,
                       max_size=8_000_000) as socket:
        async with asyncio.timeout(10):
            while True:
                message = json.loads(await socket.recv())
                if message.get("type") == "ERROR":
                    raise RuntimeError("handshake rejected")
                if (message.get("type") == "EVENT" and
                        message.get("event_info", {}).get("event") == "HANDSHAKE_SUCCESS"):
                    break
        for symbol in symbols:
            await socket.send(json.dumps({"action": "SUBSCRIBE", "type": "ORDER_BOOK",
                                          "data": {"symbol": symbol}, "token": token}))
            await asyncio.sleep(.2)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                raw = await asyncio.wait_for(socket.recv(), deadline - time.monotonic())
            except TimeoutError:
                break
            message = json.loads(raw)
            kind = message.get("type")
            if kind == "ERROR":
                counts["errors"] += 1
                break
            if kind == "EVENT":
                counts["events"] += 1
                continue
            if kind != "DATA" or message.get("subscription_type") != "ORDER_BOOK":
                continue
            counts["data"] += 1
            envelopes.add(tuple(sorted(k for k in message if isinstance(k, str))))
            payload_types.add(type(message.get("payload")).__name__)
            payload = message.get("payload")
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except ValueError:
                    counts["errors"] += 1
                    continue
            if not isinstance(payload, dict):
                continue
            # The documented gRPC message shape; WS shape must be validated live.
            shapes.add(tuple(sorted(k for k in payload if isinstance(k, str))))
            books = payload.get("order_book", payload.get("orderBook", []))
            if isinstance(books, dict):
                books = [books]
            if not isinstance(books, list):
                continue
            for book in books:
                if not isinstance(book, dict) or book.get("symbol") not in symbols:
                    continue
                seen.add(book["symbol"])
                if book.get("is_data_snapshot", book.get("isDataSnapshot")) is True:
                    counts["snapshots"] += 1
                    snapshot_symbols.add(book["symbol"])
                else:
                    counts["deltas"] += 1
                rows = book.get("rows", [])
                if isinstance(rows, list):
                    counts["rows"] += len(rows)
    print(json.dumps({"handshake": "OK", "elapsed_ms": round((time.monotonic()-started)*1000),
                      "counts": counts, "observed_symbols": sorted(seen),
                      "snapshot_symbols": sorted(snapshot_symbols), "envelope_keys": sorted(envelopes), "payload_types": sorted(payload_types), "payload_keys": sorted(shapes)}))
    return int(bool(counts["errors"]) or not set(symbols).issubset(seen)
               or not set(symbols).issubset(snapshot_symbols))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbols", nargs="+")
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()
    if (len(args.symbols) > 5 or any(not SYMBOL.fullmatch(s) for s in args.symbols)
            or not 1 <= args.seconds <= 120):
        parser.error("provide 1–5 ticker@mic symbols and 1–120 seconds")
    secret = os.environ.get("FINAM_SECRET")
    if not secret:
        print("FINAM_SECRET is not configured", file=sys.stderr)
        return 2
    try:
        auth, _ = request("/v1/sessions", secret=secret)
        token = auth["token"]
        if not isinstance(token, str) or not token:
            raise ValueError("invalid access token")
        return asyncio.run(observe(list(dict.fromkeys(args.symbols)), args.seconds, token))
    except Exception as exc:
        # Never print exception text, URLs, headers, or payloads.
        print(json.dumps({"error": type(exc).__name__}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
