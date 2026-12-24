"""Read-only shared book transport; callbacks must invalidate state on gaps."""
import asyncio
import json
import time
from impulse_hunter.ws_book_adapter import decode

async def observe(symbols, token, seconds, on_frame, on_reset, *, idle=30, connector=None):
    if connector is None:
        from websockets.asyncio.client import connect
        connector = connect
    symbols = tuple(dict.fromkeys(symbols))
    if not symbols or seconds <= 0 or idle <= 0:
        raise ValueError("invalid observation parameters")
    deadline = time.monotonic() + seconds
    failures = 0
    while time.monotonic() < deadline:
        on_reset()
        try:
            async with connector("wss://api.finam.ru/ws", open_timeout=10,
                                 close_timeout=3, max_size=8000000) as socket:
                async with asyncio.timeout(min(10, max(0, deadline-time.monotonic()))):
                    while True:
                        msg = json.loads(await socket.recv())
                        if msg.get("type") == "ERROR":
                            raise ValueError("handshake rejected")
                        if msg.get("type") == "EVENT" and msg.get("event_info", {}).get("event") == "HANDSHAKE_SUCCESS":
                            break
                for symbol in symbols:
                    if time.monotonic() >= deadline:
                        return
                    await socket.send(json.dumps({"action":"SUBSCRIBE","type":"ORDER_BOOK",
                                                  "data":{"symbol":symbol},"token":token}))
                    await asyncio.sleep(.2)
                last = time.monotonic()
                while time.monotonic() < deadline:
                    remaining = min(deadline-time.monotonic(), idle-(time.monotonic()-last))
                    raw = await asyncio.wait_for(socket.recv(), max(0,remaining))
                    observed = time.time()
                    frames = decode(raw, symbols)
                    if frames:
                        last = time.monotonic()
                        for symbol, snapshot, rows in frames:
                            on_frame(symbol, snapshot, rows, observed)
                        failures = 0
        except asyncio.CancelledError:
            raise
        except Exception:
            failures += 1
        finally:
            on_reset()
        if time.monotonic() < deadline:
            await asyncio.sleep(min(60, 2**min(failures,6), max(0,deadline-time.monotonic())))
