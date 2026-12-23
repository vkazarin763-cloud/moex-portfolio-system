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
from collections import Counter
from decimal import Decimal

from arbitrage.finam_wire import normalize_book
from arbitrage.market_data import OrderBookState, timestamp_ms
from arbitrage.live_basis import PAIRS, observe_basis
from arbitrage.rest_verify import fingerprint, rest_fingerprint, compare

from arbitrage.finam_probe import SYMBOL, request

URL = "wss://api.finam.ru/ws"


async def observe(symbols, seconds, token, paper=None, confirmed_file=None, *,
                  pair_set=None, strict_file=None, telemetry=None, on_observation=None,
                  idle_timeout=None):
    from websockets.asyncio.client import connect

    counts = {"data": 0, "events": 0, "errors": 0, "snapshots": 0,
              "deltas": 0, "rows": 0}
    seen = set()
    snapshot_symbols = set()
    shapes = set()
    envelopes = set()
    payload_types = set()
    # Unit 1 here is a diagnostic raw-size divisor, NOT a verified broker lot.
    states = {s: OrderBookState(s, Decimal("1")) for s in symbols}
    stats = {s: Counter() for s in symbols}
    row_shapes = {s: set() for s in symbols}
    actions = {s: Counter() for s in symbols}
    failures = {s: Counter() for s in symbols}
    ages = {s: [] for s in symbols}
    best_ages = {s: [] for s in symbols}
    best_samples = {}
    pairs = [p for p in (PAIRS if pair_set is None else pair_set)
             if p.left in states and p.right in states]
    strict_last = {}
    generations = Counter()
    last_received = {}
    live_delta = set()
    skews = {p.name: [] for p in pairs}
    experiments = {}
    if paper is not None:
        from arbitrage.live_paper import Experiment
        experiments = {p.name: Experiment(p, paper) for p in pairs}
    basis_counts = {p.name: Counter() for p in pairs}
    basis_last = {}
    basis_bounds = {}
    revisions = Counter()
    top_revisions = Counter()
    confirmation_counts = {p.name: Counter() for p in pairs}
    checks = {s: Counter() for s in symbols}
    rtts = {s: [] for s in symbols}

    async def verify():
        await asyncio.sleep(4)
        for _ in range(2):
            for symbol in symbols:
                before = fingerprint(states[symbol])
                rev = revisions[symbol]
                try:
                    payload, elapsed = await asyncio.to_thread(
                        request, "/v1/instruments/" + symbol + "/orderbook", token=token)
                    rest = rest_fingerprint(symbol, payload)
                    status = compare(before, fingerprint(states[symbol]), rest,
                                     revision_before=rev, revision_after=revisions[symbol],
                                     elapsed_ms=elapsed, max_rtt_ms=1000)
                    rtts[symbol].append(elapsed)
                    checks[symbol][status] += 1
                except Exception as exc:
                    checks[symbol]["error_" + type(exc).__name__] += 1
                await asyncio.sleep(.2)
            await asyncio.sleep(4)
    async def confirm_pairs():
        from arbitrage.confirmed_basis import confirmed_basis

        async def sample(symbol):
            start = time.time_ns() // 1_000_000
            payload, _ = await asyncio.to_thread(request,
                "/v1/instruments/" + symbol + "/orderbook", token=token)
            end = time.time_ns() // 1_000_000
            return rest_fingerprint(symbol, payload), (start, end)

        await asyncio.sleep(4)
        while pairs:
            for pair in pairs:
                syms = (pair.left, pair.right)
                before = tuple(fingerprint(states[s]) for s in syms)
                rev = tuple(top_revisions[s] for s in syms)
                source = tuple(b.timestamp_ms if b else None
                               for b in (states[s].best() for s in syms))
                try:
                    samples = await asyncio.gather(*(sample(s) for s in syms),
                                                   return_exceptions=True)
                    if any(isinstance(x, BaseException) for x in samples):
                        report = {"status": "rest_error"}
                    else:
                        report = confirmed_basis(pair, before,
                            tuple(fingerprint(states[s]) for s in syms),
                            tuple(x[0] for x in samples), rev,
                            tuple(top_revisions[s] for s in syms),
                            tuple(x[1] for x in samples), source)
                    confirmation_counts[pair.name][report["status"]] += 1
                    if report["status"] == "consistent_only":
                        confirmed_file.write(json.dumps(report) + "\n")
                        confirmed_file.flush()
                except Exception as exc:
                    confirmation_counts[pair.name]["error_" + type(exc).__name__] += 1
                await asyncio.sleep(5)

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
        verification = asyncio.create_task(confirm_pairs() if confirmed_file is not None else verify())
        try:
            deadline = time.monotonic() + seconds
            last_data = time.monotonic()
            while time.monotonic() < deadline:
                try:
                    remaining = deadline - time.monotonic()
                    if idle_timeout is not None:
                        remaining = min(remaining, idle_timeout - (time.monotonic() - last_data))
                    raw = await asyncio.wait_for(socket.recv(), max(0, remaining))
                except TimeoutError:
                    if time.monotonic() >= deadline:
                        break
                    raise TimeoutError('market data idle')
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
                last_data = time.monotonic()
                counts["data"] += 1
                envelopes.add(tuple(sorted(k for k in message if isinstance(k, str))))
                payload_types.add(type(message.get("payload")).__name__)
                payload = message.get("payload")
                if isinstance(payload, str):
                    try:
                        payload = json.loads(payload)
                    except ValueError:
                        counts["errors"] += 1
                        break
                if not isinstance(payload, dict):
                    counts["errors"] += 1
                    break
                # The documented gRPC message shape; WS shape must be validated live.
                shapes.add(tuple(sorted(k for k in payload if isinstance(k, str))))
                books = payload.get("order_book", payload.get("orderBook", []))
                if isinstance(books, dict):
                    books = [books]
                if (not isinstance(books, list) or not books or any(
                        not isinstance(b, dict) or b.get("symbol") not in states for b in books)):
                    counts["errors"] += 1
                    break
                touched = set()
                for book in books:
                    if not isinstance(book, dict) or book.get("symbol") not in symbols:
                        continue
                    seen.add(book["symbol"])
                    touched.add(book["symbol"])
                    revisions[book["symbol"]] += 1
                    if book.get("is_data_snapshot", book.get("isDataSnapshot")) is True:
                        counts["snapshots"] += 1
                        snapshot_symbols.add(book["symbol"])
                    else:
                        counts["deltas"] += 1
                    rows = book.get("rows", [])
                    if isinstance(rows, list):
                        counts["rows"] += len(rows)
                    symbol = book["symbol"]
                    old_top = fingerprint(states[symbol])
                    received_ms = time.time_ns() // 1_000_000
                    stats[symbol]["messages"] += 1
                    for row in rows if isinstance(rows, list) else ():
                        if isinstance(row, dict):
                            row_shapes[symbol].add(tuple(sorted(row)))
                            action = row.get("action", "omitted")
                            if type(action) in (str, int):
                                actions[symbol][str(action)[:64]] += 1
                    try:
                        normalized = normalize_book(book)
                        stats[symbol]["decoded"] += 1
                        # Row times are source times. Old resting quotes are not
                        # equivalent to network latency.
                        if normalized["rows"] and len(ages[symbol]) < 10000:
                            latest = max(timestamp_ms(r["timestamp"])
                                         for r in normalized["rows"])
                            ages[symbol].append(received_ms - latest)
                        if telemetry is not None:
                            if not 0 <= received_ms-last_received.get(symbol, received_ms) <= 30000:
                                states[symbol].clear()
                                generations[symbol] += 1
                                stats[symbol]["receive_gap"] += 1
                            last_received[symbol] = received_ms
                            if normalized["is_data_snapshot"]:
                                live_delta.discard(symbol)
                                generations[symbol] += 1
                            elif normalized["rows"]:
                                live_delta.add(symbol)
                            if any(timestamp_ms(r["timestamp"]) > received_ms for r in normalized["rows"]):
                                raise ValueError("future row")
                        states[symbol].apply(normalized)
                        stats[symbol]["applied"] += 1
                        best = states[symbol].best()
                        if best is not None:
                            stats[symbol]["two_sided"] += 1
                            if len(best_ages[symbol]) < 10000:
                                best_ages[symbol].append(received_ms - best.timestamp_ms)
                            best_samples[symbol] = {"bid": str(best.bid), "ask": str(best.ask),
                                                    "bid_raw_floor": best.bid_lots,
                                                    "ask_raw_floor": best.ask_lots}
                    except Exception as exc:
                        states[symbol].clear()
                        generations[symbol] += 1
                        stats[symbol]["rejected"] += 1
                        # Only locally defined failure categories; no payload text.
                        reason = str(exc) if type(exc) is ValueError else ""
                        safe_reasons = {"delta before snapshot", "out-of-order delta",
                                        "remove for unknown level", "inconsistent delta action",
                                        "unknown delta action", "ambiguous snapshot level",
                                        "unexpected snapshot action", "ambiguous row side",
                                        "required field missing", "invalid action",
                                        "nonpositive delta size", "conflicting field aliases"}
                        failures[symbol][reason if reason in safe_reasons else type(exc).__name__] += 1
                    if fingerprint(states[symbol]) != old_top or not states[symbol].ready:
                        top_revisions[symbol] += 1
                # Only evaluate after applying the complete received envelope.
                if touched:
                    now_ms = time.time_ns() // 1_000_000
                    available = {s: state.best() for s, state in states.items()}
                    for pair in pairs:
                        if not touched.intersection((pair.left, pair.right)):
                            continue
                        report = observe_basis(pair, available, now_ms=now_ms,
                                               max_age_ms=2000, max_skew_ms=1000)
                        if (telemetry is not None and report["status"] == "observed"
                                and not {pair.left, pair.right} <= live_delta):
                            report = {"status": "awaiting_delta"}
                        basis_counts[pair.name][report["status"]] += 1
                        a, b = available[pair.left], available[pair.right]
                        if a and b and len(skews[pair.name]) < 10000:
                            skews[pair.name].append(abs(a.timestamp_ms-b.timestamp_ms))
                        if report["status"] != "observed":
                            generations[pair.name] += 1
                        if pair.name in experiments:
                            experiments[pair.name].observe(available, now_ms)
                        if report["status"] == "observed":
                            if strict_file is not None or on_observation is not None:
                                l,r = available[pair.left],available[pair.right]
                                q = (l.bid*pair.left_scale,l.ask*pair.left_scale,
                                     r.bid*pair.right_scale,r.ask*pair.right_scale)
                                last = strict_last.get(pair.name)
                                if last is None or now_ms > last[0] and (q != last[1] or now_ms-last[0]>=1000):
                                    strict_last[pair.name] = (now_ms,q)
                                    observation = dict(status="strict_source_filter",pair=pair.name,
                                        observed_at_ms=now_ms,source_book_ms=[l.timestamp_ms,r.timestamp_ms],
                                        left_bid=str(q[0]),left_ask=str(q[1]),right_bid=str(q[2]),right_ask=str(q[3]),
                                        depth=[l.bid_lots,l.ask_lots,r.bid_lots,r.ask_lots],
                                        epoch=[generations[x] for x in (pair.name,pair.left,pair.right)],
                                        quantity_verified=False,exchange_freshness_verified=False)
                                    if strict_file is not None:
                                        strict_file.write(json.dumps(observation)+"\n")
                                        strict_file.flush()
                                    if on_observation is not None:
                                        on_observation(observation)
                            basis_last[pair.name] = report
                            mid = Decimal(report["mid_basis_rub_per_share"])
                            lo, hi = basis_bounds.get(pair.name, (mid, mid))
                            basis_bounds[pair.name] = (min(lo, mid), max(hi, mid))
        finally:
            verification.cancel()
            await asyncio.gather(verification, return_exceptions=True)
    for name, counters in confirmation_counts.items():
        if confirmed_file is not None:
            print(json.dumps({"confirmed_basis": name, "counts": counters,
                              "exchange_freshness_verified": False}))
    for name, experiment in experiments.items():
        print(json.dumps({"paper_experiment": name, "counts": experiment.counts,
                          "mode": "indicative_only", "open_at_end": experiment.position is not None}))
    if paper is not None:
        print(json.dumps({"paper_summary": [dict(strategy=k[0], mode=k[1], currency=k[2], **v)
                                            for k,v in paper.summary().items()]}, default=str))
    for symbol in symbols:
        print(json.dumps({"rest_ws_check": symbol, "counts": checks[symbol],
                          "rest_rtt_ms": rtts[symbol], "freshness_promoted": False}))
    for pair in pairs:
        bounds = basis_bounds.get(pair.name)
        print(json.dumps({"basis_monitor": pair.name, "counts": basis_counts[pair.name],
                          "last_observed": basis_last.get(pair.name),
                          "mid_range_rub_per_share": [str(x) for x in bounds] if bounds else None,
                          "quantity_verified": False, "trade_candidates_enabled": False,
                          "max_age_ms": 2000, "max_skew_ms": 1000}))
    def age_stats(values):
        if not values:
            return None
        ordered = sorted(values)
        return {"n": len(ordered), "min": ordered[0],
                "p50": ordered[(len(ordered)-1)//2],
                "p95": ordered[((len(ordered)-1)*95)//100], "max": ordered[-1]}

    if telemetry is not None:
        telemetry.update(messages=counts, gates=basis_counts,
                         skew_ms={k: age_stats(v) for k,v in skews.items()},
                         books={s: dict(rtt_ms=age_stats(rtts[s]), checks=checks[s],
                            best_age_ms=age_stats(best_ages[s]), row_age_ms=age_stats(ages[s]),
                            stats=stats[s], failures=failures[s]) for s in symbols})
    for symbol in symbols:
        print(json.dumps({"book_diagnostic": symbol, "stats": stats[symbol],
                          "row_keys": sorted(row_shapes[symbol]),
                          "actions": actions[symbol], "failures": failures[symbol],
                          "latest_row_age_ms": age_stats(ages[symbol]),
                          "oldest_best_age_ms": age_stats(best_ages[symbol]),
                          "last_valid_raw_book": best_samples.get(symbol),
                          "ready_at_end": states[symbol].ready}))
    print(json.dumps({"handshake": "OK", "elapsed_ms": round((time.monotonic()-started)*1000),
                      "counts": counts, "observed_symbols": sorted(seen),
                      "snapshot_symbols": sorted(snapshot_symbols), "envelope_keys": sorted(envelopes), "payload_types": sorted(payload_types), "payload_keys": sorted(shapes)}))
    return int(bool(counts["errors"]) or not set(symbols).issubset(seen)
               or not set(symbols).issubset(snapshot_symbols)
               or any(not stats[s]["two_sided"] or stats[s]["rejected"]
                      for s in symbols))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbols", nargs="+")
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--paper-db", help="New SQLite file for bounded indicative experiment")
    parser.add_argument("--confirmed-jsonl", help="New file for REST-bracketed research observations")
    args = parser.parse_args()
    if (len(args.symbols) > 5 or any(not SYMBOL.fullmatch(s) for s in args.symbols)
            or not 1 <= args.seconds <= 300):
        parser.error("provide 1–5 ticker@mic symbols and 1–300 seconds")
    secret = os.environ.get("FINAM_SECRET")
    if not secret:
        print("FINAM_SECRET is not configured", file=sys.stderr)
        return 2
    try:
        auth, _ = request("/v1/sessions", secret=secret)
        token = auth["token"]
        if not isinstance(token, str) or not token:
            raise ValueError("invalid access token")
        from contextlib import ExitStack
        with ExitStack() as stack:
            confirmed = stack.enter_context(open(args.confirmed_jsonl, "x", encoding="utf-8")) if args.confirmed_jsonl else None
            paper = None
            if args.paper_db:
                from pathlib import Path
                from arbitrage.paper_journal import PaperJournal
                if Path(args.paper_db).exists():
                    raise ValueError("use a new paper database per session")
                paper = PaperJournal(args.paper_db)
                stack.callback(paper.close)
            return asyncio.run(observe(list(dict.fromkeys(args.symbols)), args.seconds, token, paper, confirmed))
    except Exception as exc:
        # Never print exception text, URLs, headers, or payloads.
        print(json.dumps({"error": type(exc).__name__}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
