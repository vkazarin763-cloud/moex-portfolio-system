from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from finam_trade_api import AsyncFinamClient
from finam_trade_api.market_data import SubscribeQuoteRequest

from signal_hub.finam_marketdata import FinamMarketData
from signal_hub.market_scanner import (
    MAX_FUTURE_QUOTES_PER_RUN,
    MAX_SHARE_QUOTES_PER_RUN,
    _candidate_universe,
    _now_utc,
    _rotating_market_sample,
)


def _decimal(value) -> float | None:
    if value is None:
        return None
    raw = getattr(value, "value", value)
    try:
        result = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if result > 0 else None


def _timestamp(value) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(value.seconds + value.nanos / 1e9, tz=timezone.utc)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


async def _collect_batch(symbols: list[str], timeout_seconds: float) -> dict:
    started = perf_counter()
    snapshots: dict[str, dict] = {}
    stream_error = None
    async with AsyncFinamClient(secret=os.environ["FINAM_API_SECRET"]) as client:
        stream = client.market_data.SubscribeQuote(
            SubscribeQuoteRequest(symbols=symbols)
        )
        iterator = stream.__aiter__()
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        try:
            while len(snapshots) < len(symbols):
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    break
                try:
                    event = await asyncio.wait_for(anext(iterator), timeout=remaining)
                except StopAsyncIteration:
                    stream_error = "stream_ended_before_all_snapshots"
                    break
                except asyncio.TimeoutError:
                    stream_error = "snapshot_deadline_exceeded"
                    break
                error = getattr(event, "error", None)
                if error and getattr(error, "code", 0):
                    stream_error = f"stream_error_{error.code}: {error.description}"
                    break
                for quote in getattr(event, "quote", []):
                    symbol = str(getattr(quote, "symbol", "")).upper()
                    if symbol not in symbols or not getattr(quote, "is_data_snapshot", False):
                        continue
                    stamp = _timestamp(getattr(quote, "timestamp", None))
                    last = _decimal(getattr(quote, "last", None))
                    bid = _decimal(getattr(quote, "bid", None))
                    ask = _decimal(getattr(quote, "ask", None))
                    oi = _decimal(getattr(quote, "open_interest", None))
                    if not stamp or last is None:
                        continue
                    snapshots[symbol] = {
                        "observed_at": stamp.isoformat(),
                        "age_seconds": round((datetime.now(timezone.utc) - stamp).total_seconds(), 2),
                        "price": last,
                        "bid": bid,
                        "ask": ask,
                        "open_interest": oi,
                    }
        finally:
            cancel = getattr(stream, "cancel", None)
            if callable(cancel):
                cancel()
    return {
        "requested": len(symbols),
        "snapshot_received": len(snapshots),
        "missing_snapshot_count": len(set(symbols) - set(snapshots)),
        "elapsed_seconds": round(perf_counter() - started, 2),
        "stream_error": stream_error,
        "snapshots": snapshots,
    }


async def collect(symbols: list[str], timeout_seconds: float) -> dict:
    # Diagnostic mode: every subscription contains exactly one symbol.
    # The caller limits this experiment to a small representative sample.
    batch_size = 1
    all_snapshots: dict[str, dict] = {}
    batch_reports = []
    started = perf_counter()
    for offset in range(0, len(symbols), batch_size):
        batch = symbols[offset:offset + batch_size]
        try:
            report = await _collect_batch(batch, timeout_seconds)
        except Exception as exc:
            report = {
                "requested": len(batch),
                "snapshot_received": 0,
                "missing_snapshot_count": len(batch),
                "elapsed_seconds": 0,
                "stream_error": f"{type(exc).__name__}: {exc}",
                "snapshots": {},
            }
        all_snapshots.update(report.pop("snapshots"))
        batch_reports.append({
            "batch_number": len(batch_reports) + 1,
            "first_symbol_index": offset,
            "symbols": batch,
            **report,
        })

    ages = [item["age_seconds"] for item in all_snapshots.values()]
    missing = sorted(set(symbols) - set(all_snapshots))
    return {
        "method": "Finam official gRPC SubscribeQuote (batched)",
        "requested": len(symbols),
        "snapshot_received": len(all_snapshots),
        "missing_snapshot_count": len(missing),
        "coverage_pct": round(100 * len(all_snapshots) / len(symbols), 2) if symbols else 0,
        "elapsed_seconds": round(perf_counter() - started, 2),
        "batch_size": batch_size,
        "batch_count": len(batch_reports),
        "batches": batch_reports,
        "quote_age_seconds": {
            "max": round(max(ages), 2) if ages else None,
            "median": round(sorted(ages)[len(ages) // 2], 2) if ages else None,
            "over_60s": sum(age > 60 for age in ages),
        },
        "stream_error": next((item["stream_error"] for item in batch_reports if item["stream_error"]), None),
        "sample_missing_symbols": missing[:50],
        "sample_quotes": dict(sorted(all_snapshots.items())),
    }

async def main() -> None:
    started = perf_counter()
    now = _now_utc()
    rest_client = FinamMarketData()
    universe = _candidate_universe(rest_client)
    shares = [symbol for symbol in universe if symbol.endswith("@MISX")]
    futures = [symbol for symbol in universe if not symbol.endswith("@MISX")]
    selected = (
        _rotating_market_sample(shares, MAX_SHARE_QUOTES_PER_RUN, now, "shares")
        + _rotating_market_sample(futures, MAX_FUTURE_QUOTES_PER_RUN, now, "futures")
    )
    selected_shares = [symbol for symbol in selected if symbol.endswith("@MISX")]
    selected_futures = [symbol for symbol in selected if not symbol.endswith("@MISX")]
    # Five shares plus up to five futures from distinct MICs. Each subscription
    # still contains exactly one symbol, avoiding the server's batch-size limit.
    future_by_mic = {}
    for symbol in selected_futures:
        mic = symbol.rsplit("@", 1)[-1] if "@" in symbol else "UNKNOWN"
        future_by_mic.setdefault(mic, symbol)
    diagnostic_symbols = selected_shares[:5] + list(future_by_mic.values())[:5]
    result = await collect(diagnostic_symbols, float(os.getenv("GRPC_PROBE_TIMEOUT_SECONDS", "15")))
    result.update({
        "created_at": datetime.now(timezone.utc).isoformat(),
        "universe_total": len(universe),
        "shares_in_full_sample": len(selected_shares),
        "futures_in_full_sample": len(selected_futures),
        "diagnostic_mode": "five_shares_and_up_to_five_futures_across_distinct_mics_single_symbol_subscriptions",
        "shares_requested": len([s for s in diagnostic_symbols if s.endswith("@MISX")]),
        "futures_requested": len([s for s in diagnostic_symbols if not s.endswith("@MISX")]),
        "diagnostic_symbols": diagnostic_symbols,
        "catalogue_and_selection_seconds": round(perf_counter() - started - result["elapsed_seconds"], 2),
        "total_probe_seconds": round(perf_counter() - started, 2),
        "production_scanner_changed": False,
        "real_orders_enabled": False,
        "telegram_delivery_enabled": False,
        "virtual_ledger_enabled": False,
    })
    Path("finam-grpc-quote-probe.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in result.items() if k != "sample_quotes"}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
