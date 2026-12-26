"""Read-only shared book transport; callbacks must invalidate state on gaps."""
import asyncio
import json
import time
from impulse_hunter.ws_book_adapter import decode

async def observe(symbols, token, seconds, on_frame, on_reset, *, idle=30, connector=None, stop=None, on_quote=None, on_health=None):
    if connector is None:
        from websockets.asyncio.client import connect
        connector = connect
    symbols = tuple(dict.fromkeys(symbols))
    if not symbols or seconds <= 0 or idle <= 0:
        raise ValueError("invalid observation parameters")
    deadline = time.monotonic() + seconds
    failures = 0
    stats = {"connections": 0, "frames": 0, "errors": 0, "error_types": {}}
    health_at = 0
    def publish_health(force=False):
        nonlocal health_at
        current = time.monotonic()
        if on_health is not None and (force or current-health_at >= 10):
            on_health(stats, time.time())
            health_at = current
    async def stopped():
        while stop is not None and not stop.is_set():
            await asyncio.sleep(.2)
    async def receive(socket, timeout):
        if stop is None:
            return await asyncio.wait_for(socket.recv(), timeout)
        tasks = [asyncio.create_task(socket.recv()), asyncio.create_task(stopped())]
        try:
            done, _ = await asyncio.wait(tasks, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            if tasks[1] in done:
                raise asyncio.CancelledError()
            if tasks[0] in done:
                return tasks[0].result()
            raise TimeoutError()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    while time.monotonic() < deadline and not (stop and stop.is_set()):
        on_reset()
        stats["connections"] += 1
        publish_health(True)
        try:
            current_token = await asyncio.to_thread(token) if callable(token) else token
            if not isinstance(current_token, str) or not current_token:
                raise ValueError("invalid authorization token")
            async with connector("wss://api.finam.ru/ws", open_timeout=10,
                                 close_timeout=3, max_size=8000000) as socket:
                async with asyncio.timeout(min(10, max(0, deadline-time.monotonic()))):
                    while True:
                        msg = json.loads(await receive(socket, 10))
                        if msg.get("type") == "ERROR":
                            raise ValueError("handshake rejected")
                        if msg.get("type") == "EVENT" and msg.get("event_info", {}).get("event") == "HANDSHAKE_SUCCESS":
                            break
                for symbol in symbols:
                    if time.monotonic() >= deadline or (stop and stop.is_set()):
                        return stats
                    await socket.send(json.dumps({"action":"SUBSCRIBE","type":"ORDER_BOOK",
                                                  "data":{"symbol":symbol},"token":current_token}))
                    await asyncio.sleep(.2)
                if on_quote is not None:
                    await socket.send(json.dumps({"action":"SUBSCRIBE","type":"QUOTES","data":{"symbols":list(symbols)},"token":current_token}))
                last = time.monotonic()
                while time.monotonic() < deadline:
                    remaining = min(deadline-time.monotonic(), idle-(time.monotonic()-last))
                    raw = await receive(socket, max(0,remaining))
                    observed = time.time()
                    envelope = json.loads(raw)
                    if on_quote is not None and envelope.get("type") == "DATA" and envelope.get("subscription_type") == "QUOTES":
                        payload = envelope.get("payload")
                        if isinstance(payload, str):
                            payload = json.loads(payload)
                        if not isinstance(payload, dict):
                            raise ValueError("invalid quote payload")
                        quotes = payload.get("quote", payload.get("quotes"))
                        if isinstance(quotes, dict):
                            quotes = [quotes]
                        if not isinstance(quotes, list):
                            raise ValueError("invalid quote collection")
                        for quote in quotes:
                            try:
                                on_quote(quote, observed)
                            except ValueError as exc:
                                allowed = {"unexpected quote symbol", "missing quote timestamp", "naive quote timestamp", "missing snapshot flag", "conflicting snapshot flags", "invalid decimal representation", "invalid quote decimal", "invalid quote value", "nonfinite quote"}
                                reason = str(exc) if str(exc) in allowed else "other quote validation error"
                                reasons = stats.setdefault("quote_rejections", {})
                                reasons[reason] = reasons.get(reason, 0) + 1
                                raise
                            stats["quotes"] = stats.get("quotes", 0) + 1
                        publish_health()
                        continue
                    frames = decode(raw, symbols)
                    if frames:
                        last = time.monotonic()
                        for symbol, snapshot, rows in frames:
                            on_frame(symbol, snapshot, rows, observed)
                            stats["frames"] += 1
                        failures = 0
                    publish_health()
        except asyncio.CancelledError:
            if stop and stop.is_set():
                return stats
            raise
        except TimeoutError as exc:
            if time.monotonic() >= deadline:
                return stats
            stats["errors"] += 1
            stats["error_types"]["TimeoutError"] = stats["error_types"].get("TimeoutError", 0) + 1
            failures += 1
        except Exception as exc:
            kind = type(exc).__name__
            # Close code only: do not log server reason, payload, or token.
            if kind in {"ConnectionClosed", "ConnectionClosedError", "ConnectionClosedOK"}:
                code = getattr(getattr(exc, "rcvd", None), "code", None)
                key = str(int(code)) if isinstance(code, int) else "no_close_frame"
                codes = stats.setdefault("close_codes", {})
                codes[key] = codes.get(key, 0) + 1
            stats["error_types"][kind] = stats["error_types"].get(kind, 0) + 1
            failures += 1
            stats["errors"] += 1
        finally:
            on_reset()
            publish_health(True)
        if time.monotonic() < deadline:
            pause = min(60, 2**min(failures,6), max(0,deadline-time.monotonic()))
            if stop is None:
                await asyncio.sleep(pause)
            else:
                try:
                    await asyncio.wait_for(stopped(), pause)
                except TimeoutError:
                    pass
    return stats
