
"""Bounded read-only forward observer. No accounts, orders, LLM or database."""
import json
import asyncio
import uuid
import math
import os
import threading
import signal
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from detector import ImpulseDetector
from catalyst import CatalystWorker
from paper_coordinator import PaperCoordinator
from market_state import MarketState
from book_probe import BookProbe
from live_snapshot import save_snapshot
from live_health import LiveHealth

BASE_SYMBOLS = ("VKCO@MISX", "SBER@MISX", "YDEX@MISX")
UNIVERSES = {"3": BASE_SYMBOLS, "10": BASE_SYMBOLS + tuple(s + "@MISX" for s in ("GAZP", "LKOH", "T", "OZON", "VTBR", "GMKN", "ROSN"))}
def configured_symbols():
    custom = os.environ.get("IMPULSE_SYMBOLS")
    if custom is None:
        return UNIVERSES[os.environ.get("IMPULSE_UNIVERSE", "3")]
    import re
    symbols = tuple(dict.fromkeys(s.strip() for s in custom.split(",")))
    if not symbols or any(not re.fullmatch(r"[A-Za-z0-9_.-]+@[A-Z0-9]{4}", s) for s in symbols):
        raise ValueError("invalid configured instrument list")
    if os.environ.get("IMPULSE_BOOK_TRANSPORT") != "ws_all":
        raise ValueError("custom universe requires ws_all")
    return symbols

SYMBOLS = configured_symbols()
MAX_AGE = 30.0
DURATION = int(os.environ.get("IMPULSE_OBSERVE_SECONDS", "120"))
CONTINUOUS = os.environ.get("IMPULSE_CONTINUOUS", "0") == "1"
if not (
    1 <= DURATION <= 86400 if CONTINUOUS
    else DURATION in (120, 600, 1200)
):
    raise ValueError("unsupported observation duration")
LOCK = threading.Lock()
STOP = threading.Event()
CALL_LOCK = threading.Lock()
ACTIVE_CALLS = set()


def request_stop(signum, frame):
    STOP.set()


def cancel_on_stop():
    STOP.wait()
    with CALL_LOCK:
        calls = list(ACTIVE_CALLS)
    for call in calls:
        try:
            call.cancel()
        except Exception:
            pass



def now():
    return datetime.now(timezone.utc)


def emit(event, **fields):
    with LOCK:
        print(json.dumps({"event": event, **fields}, ensure_ascii=False), flush=True)


def ts(value):
    return value.ToDatetime(tzinfo=timezone.utc) if value.seconds > 0 else None


def iso(value):
    return value.isoformat() if value is not None else None


def delay(observed, source):
    return round((observed - source).total_seconds(), 3) if source else None


def number(value):
    try:
        v = float(value.value)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError, AttributeError):
        return None


def error_code(exc):
    try:
        return exc.code().name
    except Exception:
        return type(exc).__name__


class BookResyncNeeded(Exception):
    pass


def observe_stream(label, rpc, make_request, handle, deadline, on_disconnect=None):
    stats = Counter()
    failures = 0
    while not STOP.is_set() and deadline - time.monotonic() > 0.1:
        remaining = deadline - time.monotonic()
        stats["connections"] += 1
        opened = now()
        emit("stream_open", stream=label, attempt=stats["connections"], at=iso(opened))
        terminal = "ENDED"
        call = None
        try:
            call = rpc(make_request(), timeout=remaining)
            with CALL_LOCK:
                ACTIVE_CALLS.add(call)
            if STOP.is_set():
                call.cancel()
            for response in call:
                if STOP.is_set():
                    break
                stats["messages"] += 1
                if handle(response, now()) is True:
                    failures = 0  # verified fresh book after recovery
                if time.monotonic() >= deadline:
                    break
        except BookResyncNeeded:
            terminal = "BOOK_RESYNC"
            stats["resync_requests"] += 1
            # Never open a replacement if we cannot cancel the old subscription.
            try:
                cancel = getattr(call, "cancel", None)
                done = getattr(call, "done", None)
                if not callable(cancel) or (not cancel() and not (callable(done) and done())):
                    terminal = "BOOK_CANCEL_UNVERIFIED"
            except Exception:
                terminal = "BOOK_CANCEL_UNVERIFIED"
        except Exception as exc:
            terminal = error_code(exc)
        with CALL_LOCK:
            ACTIVE_CALLS.discard(call)
        closed = now()
        emit("stream_close", stream=label, terminal=terminal, at=iso(closed))
        if STOP.is_set() or deadline - time.monotonic() <= 0.5:
            break
        if on_disconnect is not None:
            on_disconnect()
        if terminal not in {"ENDED", "UNAVAILABLE", "DEADLINE_EXCEEDED", "CANCELLED", "INTERNAL", "BOOK_RESYNC"}:
            stats["fatal_errors"] += 1
            break
        failures += 1
        stats["early_ends"] += 1
        if not CONTINUOUS and (failures >= 3 or stats["connections"] >= 8):
            stats["retry_limit"] += 1
            break
        pause = min(2 ** min(failures - 1, 6), 60, max(0, deadline - time.monotonic()))
        emit("stream_gap", stream=label, from_at=iso(closed), retry_in_seconds=pause)
        STOP.wait(pause)
    return dict(stats)


def main():
    if CONTINUOUS:
        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
        threading.Thread(
            target=cancel_on_stop, daemon=True
        ).start()
    from finam_trade_api import FinamClient
    from finam_trade_api.news import SubscribeNewsRequest
    from finam_trade_api.market_data import SubscribeQuoteRequest, SubscribeOrderBookRequest

    secret = os.environ.get("FINAM_API_SECRET")
    if not secret:
        emit("error", code="missing_secret")
        return 1
    try:
        with FinamClient(secret=secret) as client:
            token = client.get_token()
            if not token:
                emit("error", code="authentication_unverified")
                return 1
            started = now()
            deadline = time.monotonic() + DURATION
            emit("observer_start", at=iso(started), symbols=SYMBOLS, seconds=DURATION,
                 fresh_quote_max_age_seconds=MAX_AGE)
            news_counts = Counter()
            seen = set()
            seen_news_ids = set()
            sources = Counter()
            quote_counts = {s: Counter() for s in SYMBOLS}
            last_seen = {}
            age_ranges = {}
            detector = ImpulseDetector()
            health = LiveHealth()
            transport = os.environ.get("IMPULSE_BOOK_TRANSPORT", "grpc")
            if transport not in ("grpc", "ws", "ws_all"):
                raise ValueError("unsupported book transport")

            def diagnostics():
                current = time.time()
                return health.snapshot(current, transport, detector.diagnostics(current), SYMBOLS)
            impulses = Counter()
            catalyst = CatalystWorker(emit)
            paper = PaperCoordinator(emit, started.timestamp() + DURATION)
            market = MarketState()
            volume_coverage = Counter()
            books = {symbol: BookProbe() for symbol in SYMBOLS}

            def book_worker(symbol):
                probe = books[symbol]
                def disconnect():
                    probe.reset()
                    paper.reset_symbol(symbol)
                def request():
                    disconnect()
                    return SubscribeOrderBookRequest(symbol=symbol)
                recovering = False
                def handle(response, observed):
                    nonlocal recovering
                    had_book = probe.levels is not None
                    eligible = probe.stats["paper_eligible_frames"]
                    empty_before = probe.stats["empty_snapshots"]
                    invalid = False
                    def on_frame(result, snapshot, valid):
                        nonlocal invalid, recovering
                        if not valid:
                            invalid = True
                        paper.frame(symbol, observed.timestamp(), result, snapshot, valid)
                        if recovering and result is not None and valid:
                            probe.stats["resync_recovered"] += 1
                            recovering = False
                    probe.response(response, observed, symbol, on_frame)
                    if (probe.stats["empty_snapshots"] > empty_before
                            and probe.levels is None and response.order_book
                            and response.order_book[-1].symbol == symbol
                            and response.order_book[-1].is_data_snapshot
                            and not response.order_book[-1].rows):
                        return False
                    # Allow a replacement snapshot in the same response, but
                    # do not continue on a broken reconstruction.
                    if invalid and (probe.levels is None or not probe.usable()):
                        recovering = True
                        emit("book_resync", symbol=symbol, at=iso(observed),
                             previously_seeded=had_book)
                        raise BookResyncNeeded()
                    return probe.stats["paper_eligible_frames"] > eligible and probe.usable()
                return observe_stream("order_book:" + symbol,
                                      client.market_data.SubscribeOrderBook,
                                      request, handle, deadline, disconnect)

            def quote_request():
                detector.reset()  # do not span stream reconnects
                paper.reset()
                market.reset()
                return SubscribeQuoteRequest(symbols=SYMBOLS)

            def news_request():
                request = SubscribeNewsRequest()
                # Replay a short overlapping interval after reconnect, deduplicate by version.
                getattr(request, "from").FromDatetime(started - timedelta(minutes=2))
                return request

            def news_handler(response, observed):
                if not response.items:
                    news_counts["heartbeats"] += 1
                for item in response.items:
                    key = (item.source, item.id, item.version)
                    if key in seen:
                        news_counts["duplicates"] += 1
                        continue
                    seen.add(key)
                    identity = (item.source, item.id)
                    revision = identity in seen_news_ids or item.version > 1
                    seen_news_ids.add(identity)
                    published = ts(item.published_at)
                    received = ts(item.received_at)
                    updated = ts(item.updated_at)
                    sources[item.source] += 1
                    category = ("unknown_time" if published is None else
                                "future_timestamp" if published > observed else
                                "new_publication" if published >= started else "older_publication")
                    if revision:
                        category = "revision"
                    news_counts[category] += 1
                    if item.deleted:
                        news_counts["deleted"] += 1
                    catalyst.news(item, published, observed)
                    emit("news", source=item.source, id=str(item.id), version=item.version,
                         category=category, deleted=item.deleted, symbols=list(item.symbols),
                         published_at=iso(published), provider_received_at=iso(received),
                         updated_at=iso(updated), observed_at=iso(observed),
                         publication_age_seconds=delay(observed, published),
                         provider_received_age_seconds=delay(observed, received))

            def quote_handler(response, observed):
                if response.HasField("error") and response.error.code:
                    emit("quote_stream_error", code=int(response.error.code))
                    raise RuntimeError("quote_provider_error")
                for quote in response.quote:
                    present = {field.name for field, _ in quote.ListFields()}
                    fields = {k: number(getattr(quote, k)) for k in ("last", "bid", "ask", "volume") if k in present}
                    for k in ("bid_time", "ask_time"):
                        if k in present:
                            t = ts(getattr(quote, k))
                            fields[k] = t.timestamp() if t else None
                    handle_quote(quote.symbol, ts(quote.timestamp), bool(quote.is_data_snapshot), fields, present, observed)

            def handle_quote(symbol, stamp, snapshot, fields, present, observed):
                if symbol not in quote_counts:
                    emit("unexpected_symbol", symbol=symbol)
                    return
                counts = quote_counts[symbol]
                counts["quotes"] += 1
                age = delay(observed, stamp)
                price = fields.get('last')
                health.quote(symbol, observed.timestamp(), age, snapshot)
                for field in ("last", "bid", "ask", "volume"):
                    counts[field + ("_present" if field in present else "_absent")] += 1
                if "last" not in present:
                    counts["partial_without_last"] += 1
                    price = None
                elif price is None or price <= 0:
                    counts["present_invalid_last"] += 1
                counts["snapshots" if snapshot else "updates"] += 1
                if age is None:
                    counts["missing_timestamp"] += 1
                elif age < 0:
                    counts["future_timestamp"] += 1
                elif age > MAX_AGE:
                    counts["stale"] += 1
                else:
                    counts["fresh"] += 1
                    if not snapshot:
                        counts["fresh_updates"] += 1
                if price is None or price <= 0:
                    counts["invalid_last"] += 1
                previous = last_seen.get(symbol)
                if previous and stamp and stamp < previous:
                    counts["out_of_order"] += 1
                elif stamp:
                    last_seen[symbol] = stamp
                if age is not None:
                    bounds = age_ranges.setdefault(symbol, [age, age])
                    bounds[0] = min(bounds[0], age)
                    bounds[1] = max(bounds[1], age)
                if stamp is not None:
                    source_t, observed_t = stamp.timestamp(), observed.timestamp()
                    market.update(symbol, source_t, observed_t, fields, snapshot)
                    feature = market.volume_feature(symbol, source_t, observed_t) if not snapshot and price is not None and price > 0 else None
                    if feature is not None:
                        volume_coverage[symbol] += 1
                        if feature["volume_accelerated"]:
                            counts["volume_acceleration_samples"] += 1
                    for candidate in detector.update(symbol, source_t, observed_t, price, snapshot):
                        candidate["volume_feature"] = feature
                        candidate["volume_confirmed"] = bool(feature and feature["volume_accelerated"])
                        impulses[symbol] += 1
                        emit("impulse_candidate", **candidate)
                        catalyst.price(candidate, observed)
                        paper.signal(candidate)
                if counts["quotes"] <= 3:
                    emit("quote_sample", symbol=symbol, at=iso(stamp), observed_at=iso(observed),
                         age_seconds=age, snapshot=snapshot, last=price,
                         bid=fields.get('bid'), ask=fields.get('ask'),
                         volume=fields.get('volume'), present_fields=sorted(present))

            snapshot_root = os.environ.get("IMPULSE_RUNTIME_ROOT")
            run_id = os.environ.get("GITHUB_RUN_ID") or "vps-" + uuid.uuid4().hex
            snapshot_stop = threading.Event()

            def snapshot_worker():
                while not snapshot_stop.is_set():
                    try:
                        save_snapshot(snapshot_root, run_id, paper, diagnostics=diagnostics())
                    except Exception as exc:
                        emit("snapshot_error", code=type(exc).__name__)
                    snapshot_stop.wait(60)

            worker = None
            if CONTINUOUS and snapshot_root:
                worker = threading.Thread(
                    target=snapshot_worker, daemon=True
                )
                worker.start()

            def shared_worker():
                from impulse_hunter.ws_book_bridge import BookBridge
                from impulse_hunter.ws_transport import observe
                bridge = BookBridge(books, paper)
                from impulse_hunter.ws_quote_adapter import normalize_quote
                def reset():
                    health.book_reset()
                    bridge.reset()
                    if transport == "ws_all":
                        detector.reset()
                        paper.reset()
                        market.reset()
                        last_seen.clear()
                def quote_frame(raw, observed):
                    symbol, stamp, snapshot, values = normalize_quote(raw, SYMBOLS)
                    fields = {k: float(v) for k, v in values.items()}
                    if any(not math.isfinite(v) for v in fields.values()):
                        raise ValueError("nonfinite quote")
                    handle_quote(symbol, stamp, snapshot, fields, set(fields), datetime.fromtimestamp(observed, timezone.utc))
                def tracked_book(symbol, snapshot, rows, observed):
                    bridge.frame(symbol, snapshot, rows, observed)
                    health.book(symbol, observed, books[symbol].usable() and symbol not in bridge.quarantined)
                return asyncio.run(observe(SYMBOLS, client.get_token, max(.01, deadline-time.monotonic()),
                                           tracked_book, reset, stop=STOP,
                                           on_quote=quote_frame if transport == "ws_all" else None,
                                           on_health=health.transport))
            try:
                with ThreadPoolExecutor(max_workers=3 if transport != "grpc" else 2 + len(SYMBOLS)) as pool:
                    nf = pool.submit(observe_stream, "news", client.news.SubscribeNews,
                                     news_request, news_handler, deadline)
                    qf = None if transport == "ws_all" else pool.submit(observe_stream, "quotes", client.market_data.SubscribeQuote,
                                     quote_request, quote_handler, deadline, paper.reset)
                    if transport != "grpc":
                        shared = pool.submit(shared_worker)
                        news_stream = nf.result()
                        shared_stats = shared.result()
                        quote_stream = qf.result() if qf is not None else {"messages": shared_stats.get("quotes", 0), "shared_transport": True, "fatal_errors": int(not shared_stats.get("quotes") and not STOP.is_set())}
                        book_streams = {symbol: {"shared_transport": True} for symbol in SYMBOLS}
                        emit("shared_book_stream", **shared_stats)
                    else:
                        bfs = {symbol: pool.submit(book_worker, symbol) for symbol in SYMBOLS}
                        news_stream, quote_stream = nf.result(), qf.result()
                        book_streams = {symbol: future.result() for symbol, future in bfs.items()}
            finally:
                snapshot_stop.set()
                if worker is not None:
                    worker.join()

            paper_summary = paper.close()
            catalyst_summary = catalyst.close()

            if CONTINUOUS and snapshot_root:
                try:
                    save_snapshot(
                        snapshot_root, run_id, paper,
                        phase="interrupted" if STOP.is_set() else "finished", diagnostics=diagnostics()
                    )
                except Exception as exc:
                    emit("snapshot_error", code=type(exc).__name__)

            emit("observer_summary", started_at=iso(started), ended_at=iso(now()),
                 news_stream=news_stream, quote_stream=quote_stream,
                 order_books={symbol: {"stream": book_streams[symbol],
                                      "counts": books[symbol].summary()}
                              for symbol in SYMBOLS},
                 paper_book_source="shared_ws_snapshot_delta_stream" if transport != "grpc" else "dedicated_snapshot_delta_stream",
                 news=dict(news_counts), sources=dict(sources),
                 quotes={s: dict(c) for s, c in quote_counts.items()},
                 impulse_candidates=dict(impulses), catalyst=catalyst_summary, paper=paper_summary,
                 market_state=market.summary(), volume_feature_coverage=dict(volume_coverage),
                 quote_age_min_max_seconds=age_ranges,
                 quote_latest_timestamp={s: iso(t) for s, t in last_seen.items()},
                 safety="paper only, no orders")
            # No messages on a quiet session is inconclusive, not proof of failure.
            return int(bool(news_stream.get("fatal_errors") or quote_stream.get("fatal_errors")
                            or news_stream.get("retry_limit") or quote_stream.get("retry_limit")
                            or any(s.get("fatal_errors") or s.get("retry_limit") for s in book_streams.values())
                            or catalyst_summary.get("worker_alive") or catalyst_summary.get("worker_errors")))
    except Exception as exc:
        emit("error", code=error_code(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
