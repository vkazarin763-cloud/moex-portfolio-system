from __future__ import annotations

import hashlib
import json
import math
import os
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock, local
from time import perf_counter, sleep
from statistics import median
from typing import Any

from .agents.core import review_candidate
from .agents.gigachat import GigaChatReviewer
from .agents.groq import GroqReviewer
from .agents.providers import FallbackAIReviewer
from .finam_marketdata import FinamMarketData
from .moex_volatility import (
    fetch_moex_volatility_leaders,
    map_moex_leaders_to_finam,
    prioritize_rotating_sample,
)
from .technical_confirmation import analyze_technical_confirmation
from .trade_planner import build_trade_plan
from .signal_quality import calculate_signal_quality_score
from .early_move_radar import analyze_early_move

# Qualification status does not restrict the shadow scanner universe.
# Only shares and futures are included; options remain out of scope.
MAX_AI_REVIEWS = 8
MAX_FUTURES_TO_SCAN = 20
MAX_SHARES_TO_SCAN = 40
MAX_SHARES_FOR_H1_PREFILTER = 80
# Finam exposes one REST quote request per instrument (200 requests/minute).
# Rotate bounded samples across every MIC instead of exhausting the API/time limit.
MAX_FUTURE_QUOTES_PER_RUN = 800
MAX_SHARE_QUOTES_PER_RUN = 300
QUOTE_ROTATION_SLOT_SECONDS = 900


def _rotating_market_sample(
    symbols: list[str] | set[str],
    limit: int,
    now: datetime,
    salt: str,
) -> list[str]:
    """Select a deterministic, rotating, MIC-stratified sample from the full universe."""
    values = sorted(set(symbols))
    if limit <= 0 or not values:
        return []
    if len(values) <= limit:
        return values
    slot = int(now.timestamp() // QUOTE_ROTATION_SLOT_SECONDS)
    groups: dict[str, list[str]] = {}
    for symbol in values:
        _, separator, mic = symbol.rpartition("@")
        market = mic.upper() if separator and mic else "UNKNOWN"
        groups.setdefault(market, []).append(symbol)
    ranked = {
        market: sorted(
            items,
            key=lambda item: hashlib.sha256(
                f"{salt}|{slot}|{item}".encode("utf-8")
            ).hexdigest(),
        )
        for market, items in groups.items()
    }
    selected: list[str] = []
    offsets = {market: 0 for market in ranked}
    markets = sorted(ranked)
    while len(selected) < limit:
        progressed = False
        for market in markets:
            index = offsets[market]
            if index < len(ranked[market]):
                selected.append(ranked[market][index])
                offsets[market] = index + 1
                progressed = True
                if len(selected) >= limit:
                    break
        if not progressed:
            break
    return selected


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _pace_request_start(
    lock: Lock,
    next_request_at: list[float],
    interval_seconds: float,
) -> None:
    """Serialize request starts across workers to stay below shared API limits."""
    with lock:
        wait_seconds = next_request_at[0] - perf_counter()
        if wait_seconds > 0:
            sleep(wait_seconds)
        next_request_at[0] = perf_counter() + interval_seconds


def _http_status_from_exception(exc: Exception) -> int | None:
    """Extract HTTP status consistently from urllib and requests-style exceptions."""
    response = getattr(exc, "response", None)
    status = (
        getattr(exc, "code", None)
        or getattr(response, "status_code", None)
        or getattr(exc, "status_code", None)
    )
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def _quote_http_diagnostics(errors: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize quote HTTP failures by status and Finam MIC without dropping symbols."""
    by_mic: dict[str, dict[str, int]] = {}
    samples: list[dict[str, Any]] = []
    for item in errors:
        status = item.get("http_status")
        if status is None:
            continue
        instrument = str(item.get("instrument") or "")
        _, separator, mic = instrument.rpartition("@")
        mic = mic.upper() if separator and mic else "UNKNOWN"
        status_key = str(status)
        counts = by_mic.setdefault(mic, {})
        counts[status_key] = counts.get(status_key, 0) + 1
        if len(samples) < 40:
            samples.append({
                "instrument": instrument[:80],
                "mic": mic,
                "http_status": int(status),
                "error_type": str(item.get("error_type") or "HTTPError")[:80],
                "reason": str(item.get("reason") or "")[:300],
            })
    return {
        "quote_http_status_counts_by_mic": {
            mic: dict(sorted(counts.items()))
            for mic, counts in sorted(by_mic.items())
        },
        "quote_http_error_samples": samples,
    }


def _positive_finite_quote_number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) and parsed > 0 else None


def _prime_worker_asset_directory(worker: FinamMarketData, catalogue: FinamMarketData) -> None:
    """Reuse the run's verified symbol map without sharing HTTP sessions."""
    if catalogue._assets_by_ticker is None:
        raise RuntimeError("Finam asset catalogue must be loaded before starting workers")
    worker._assets_by_ticker = dict(catalogue._assets_by_ticker)
    worker._assets_metadata = list(catalogue._assets_metadata or [])
    worker.account_id = getattr(catalogue, "account_id", None)
    # Reuse the already-authenticated read-only bearer token; avoid one auth
    # request per symbol and keep worker sessions isolated.
    token = getattr(catalogue, "token", None)
    if token:
        worker.token = token


def _future_expiration(asset: dict[str, Any]) -> tuple[bool, bool]:
    """Return (expired, has_expiration); malformed dates are treated as expired."""
    details = asset.get("future_details")
    raw = details.get("expiration_date") if isinstance(details, dict) else None
    if raw in (None, ""):
        raw = asset.get("expiration_date")
    if raw in (None, ""):
        return False, False
    try:
        if isinstance(raw, dict):
            year, month, day = int(raw["year"]), int(raw["month"]), int(raw["day"])
            expiry = datetime(year, month, day, tzinfo=timezone.utc).date()
        else:
            text = str(raw).strip()
            try:
                expiry = datetime.fromisoformat(text.replace("Z", "+00:00")).date()
            except ValueError:
                expiry = datetime.strptime(text[:10], "%Y-%m-%d").date()
    except (KeyError, TypeError, ValueError, OverflowError):
        return True, True
    return expiry < _now_utc().date(), True


def _is_active_future_asset(asset: dict[str, Any]) -> tuple[bool, str | None]:
    """Accept only explicitly typed Finam futures; reject expired dated contracts."""
    kind = str(asset.get("type") or "").strip().lower()
    if kind.startswith("type_"):
        kind = kind[5:]
    if kind not in {"future", "futures"}:
        return False, "non_future_type"
    details = asset.get("future_details")
    if not isinstance(details, dict) or not details:
        return False, "missing_future_details"
    expired, has_expiration = _future_expiration(asset)
    if expired:
        return False, "expired_or_invalid_expiration"
    return True, None if has_expiration else "no_expiration_date"


def _candidate_universe(client: FinamMarketData) -> list[str]:
    """Include active Finam MISX shares and explicitly typed, non-expired futures."""
    client._load_assets()
    symbols: list[str] = []
    diagnostics: dict[str, Any] = {
        "share_source": "active Finam MISX shares catalogue",
        "catalogue_load": getattr(client, "_assets_load_diagnostics", {"only_active": "unknown"}),
        "share_status": "available",
        "finam_matched_shares": 0,
        "future_classification": {
            "accepted": 0,
            "excluded_non_future_type": 0,
            "excluded_missing_future_details": 0,
            "excluded_expired_or_invalid_expiration": 0,
            "accepted_without_expiration_date": 0,
            "metadata_pending": 0,
        },
    }
    shares = set()
    futures = set()
    classification = diagnostics["future_classification"]
    # Preserve a bounded, non-sensitive view of the actual catalogue schema.
    # Finam's public docs describe these fields as strings but do not enumerate
    # the runtime type values; never broaden eligibility based on guesses.
    type_counts: dict[str, int] = {}
    mic_counts: dict[str, int] = {}
    asset_key_counts: dict[str, int] = {}
    schema_samples: list[dict[str, Any]] = []
    for asset in client._assets_metadata or []:
        raw_type = str(asset.get("type") or "<missing>").strip()
        raw_mic = str(asset.get("mic") or "<missing>").strip().upper()
        type_counts[raw_type] = type_counts.get(raw_type, 0) + 1
        mic_counts[raw_mic] = mic_counts.get(raw_mic, 0) + 1
        for key in asset:
            asset_key_counts[key] = asset_key_counts.get(key, 0) + 1
        if len(schema_samples) < 12:
            schema_samples.append({
                "ticker": str(asset.get("ticker") or "")[:40],
                "symbol": str(asset.get("symbol") or "")[:60],
                "mic": raw_mic[:20],
                "type": raw_type[:80],
                "keys": sorted(str(key) for key in asset.keys())[:40],
                "is_archived": asset.get("is_archived"),
                "is_active": asset.get("is_active"),
                "has_future_details": isinstance(asset.get("future_details"), dict),
                "has_option_details": isinstance(asset.get("option_details"), dict),
            })
    diagnostics["catalogue_schema"] = {
        "type_values": dict(sorted(type_counts.items(), key=lambda item: item[1], reverse=True)[:30]),
        "mic_values": dict(sorted(mic_counts.items(), key=lambda item: item[1], reverse=True)[:30]),
        "field_presence_counts": dict(sorted(asset_key_counts.items(), key=lambda item: item[1], reverse=True)[:40]),
        "samples": schema_samples,
    }
    for asset in client._assets_metadata or []:
        mic = str(asset.get("mic") or "").upper()
        kind = str(asset.get("type") or "").strip().lower()
        ticker = str(asset.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        normalized_kind = kind[5:] if kind.startswith("type_") else kind
        if mic == "MISX" and normalized_kind in {"equities", "share", "shares", "stock"}:
            shares.add(ticker)
        if normalized_kind in {"future", "futures"}:
            candidate_symbol = f"{ticker}@{mic}" if mic else ticker
            if isinstance(asset.get("future_details"), dict) and asset.get("future_details"):
                accepted, note = _is_active_future_asset(asset)
                if accepted:
                    futures.add(candidate_symbol)
                    classification["accepted"] += 1
                    if note == "no_expiration_date":
                        classification["accepted_without_expiration_date"] += 1
                elif note == "expired_or_invalid_expiration":
                    classification["excluded_expired_or_invalid_expiration"] += 1
                else:
                    classification["excluded_missing_future_details"] += 1
            else:
                futures.add(candidate_symbol)
                classification["metadata_pending"] += 1
        else:
            classification["excluded_non_future_type"] += 1
    for ticker in sorted(shares):
        try:
            symbols.append(client.resolve_symbol(ticker))
        except LookupError:
            continue
    diagnostics["finam_matched_shares"] = len(symbols)
    resolved_futures = []
    for symbol in sorted(futures):
        try:
            resolved = client.resolve_symbol(symbol)
            symbols.append(resolved)
            resolved_futures.append(resolved)
        except LookupError:
            continue
    diagnostics["futures_source"] = "all active Finam futures markets; ranked by quote open interest"
    diagnostics["futures_eligible_candidates"] = len(futures)
    diagnostics["futures_symbols"] = resolved_futures
    diagnostics["qualification_filter"] = "disabled"
    diagnostics["futures_excluded_qualified_only"] = []
    diagnostics["futures_excluded_count"] = 0
    diagnostics["futures_excluded_non_moex_mic"] = {}
    diagnostics["futures_excluded_non_moex_mic_count"] = 0
    client._universe_diagnostics = diagnostics
    return list(dict.fromkeys(symbols))



def _validate_future_candidates(
    client: FinamMarketData,
    candidates: list[str],
    quotes: dict[str, dict[str, Any]],
    limit: int = MAX_FUTURES_TO_SCAN,
    detail_fetcher=None,
) -> tuple[list[str], dict[str, Any]]:
    """Validate a bounded high-OI shortlist against authoritative GetAsset metadata."""
    shortlist = sorted(
        candidates,
        key=lambda symbol: (float(quotes[symbol].get("open_interest") or 0), symbol),
        reverse=True,
    )[: max(limit * 2, limit)]
    checked = 0
    accepted: list[str] = []
    excluded_expired = 0
    excluded_invalid = 0
    errors = 0
    error_samples: list[dict[str, Any]] = []
    metadata_latencies: list[dict[str, Any]] = []
    metadata_started = perf_counter()
    request_lock = Lock()
    next_request_at = 0.0

    def fetch(symbol: str) -> tuple[str, dict[str, Any]]:
        nonlocal next_request_at
        fetch_details = detail_fetcher or client.asset_details
        # Finam documents a 200 requests/minute limit across read endpoints.
        # Pace this metadata stage separately from the concurrent quote stage.
        with request_lock:
            wait_seconds = next_request_at - perf_counter()
            if wait_seconds > 0:
                sleep(wait_seconds)
            next_request_at = perf_counter() + 0.40
        started = perf_counter()
        try:
            details = fetch_details(symbol)
            metadata_latencies.append({
                "instrument": symbol[:80],
                "status": "success",
                "elapsed_seconds": round(perf_counter() - started, 4),
            })
            return symbol, details
        except Exception as exc:
            metadata_latencies.append({
                "instrument": symbol[:80],
                "status": "error",
                "elapsed_seconds": round(perf_counter() - started, 4),
                "error_type": type(exc).__name__[:80],
                "http_status": _http_status_from_exception(exc),
            })
            raise

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {pool.submit(fetch, symbol): symbol for symbol in shortlist}
        for future in as_completed(jobs):
            checked += 1
            try:
                symbol, details = future.result()
                valid, note = _is_active_future_asset(details)
                if valid:
                    accepted.append(symbol)
                elif note == "expired_or_invalid_expiration":
                    expired, has_expiration = _future_expiration(details)
                    if expired and has_expiration:
                        excluded_expired += 1
                    else:
                        excluded_invalid += 1
                else:
                    excluded_invalid += 1
            except Exception as exc:
                errors += 1
                if len(error_samples) < 8:
                    response = getattr(exc, "response", None)
                    error_samples.append({
                        "instrument": jobs[future],
                        "error": f"{type(exc).__name__}: {str(exc)[:220]}",
                        "http_status": (
                            _http_status_from_exception(exc)
                        ),
                    })
    accepted.sort(
        key=lambda symbol: (float(quotes[symbol].get("open_interest") or 0), symbol),
        reverse=True,
    )
    elapsed_values = sorted(item["elapsed_seconds"] for item in metadata_latencies)
    p95_index = max(0, math.ceil(len(elapsed_values) * 0.95) - 1)
    latency_summary = {
        "count": len(elapsed_values),
        "successes": sum(item["status"] == "success" for item in metadata_latencies),
        "errors": sum(item["status"] == "error" for item in metadata_latencies),
        "min_seconds": elapsed_values[0] if elapsed_values else None,
        "median_seconds": round(median(elapsed_values), 4) if elapsed_values else None,
        "p95_seconds": elapsed_values[p95_index] if elapsed_values else None,
        "max_seconds": elapsed_values[-1] if elapsed_values else None,
        "total_stage_elapsed_seconds": round(perf_counter() - metadata_started, 4),
        "samples": metadata_latencies[:40],
    }
    return accepted[:limit], {
        "shortlist_size": len(shortlist),
        "details_checked": checked,
        "accepted": min(len(accepted), limit),
        "excluded_expired_or_invalid": excluded_expired + excluded_invalid,
        "metadata_errors": errors,
        "metadata_error_samples": error_samples,
        "metadata_request_latency": latency_summary,
        "request_spacing_seconds": 0.40,
        "validation_source": "Finam GET /v1/assets/{symbol}",
    }


def _resolve_finam_index_symbol(client: FinamMarketData, ticker: str) -> str:
    """Resolve an exact active Finam index identity without assuming its MIC."""
    try:
        return client.resolve_symbol(ticker)
    except LookupError:
        matches = []
        for asset in getattr(client, "_assets_metadata", None) or []:
            kind = str(asset.get("type") or "").strip().lower()
            if kind not in {"index", "indices"} or asset.get("is_archived"):
                continue
            asset_ticker = str(asset.get("ticker") or "").strip().upper()
            asset_symbol = str(asset.get("symbol") or "").strip()
            if asset_ticker == ticker.upper() or asset_symbol.split("@", 1)[0].upper() == ticker.upper():
                if asset_symbol:
                    matches.append(asset_symbol)
        matches = sorted(set(matches))
        if len(matches) == 1:
            return client.resolve_symbol(matches[0])
        raise LookupError(
            f"{ticker} is not present as a unique active Finam index; "
            f"exact_catalogue_matches={matches[:5]}"
        )


def _fetch_finam_imoex_context(
    client: FinamMarketData,
    now: datetime,
    diagnostics: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Fetch broad-market D1 context from Finam's verified IMOEX instrument.

    Only completed daily candles are used. Missing, stale or malformed data is unknown.
    """
    try:
        symbol = _resolve_finam_index_symbol(client, "IMOEX")
        bars = client.historical_bars(
            symbol, "TIME_FRAME_D", now - timedelta(days=120), now
        )
        current = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        moscow_today = current.astimezone(
            __import__("zoneinfo").ZoneInfo("Europe/Moscow")
        ).date()
        completed = []
        for bar in bars:
            stamp = datetime.fromisoformat(
                str(bar["timestamp"]).replace("Z", "+00:00")
            )
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if stamp.astimezone(
                __import__("zoneinfo").ZoneInfo("Europe/Moscow")
            ).date() >= moscow_today:
                continue
            close = bar.get("close")
            if isinstance(close, dict):
                close = close.get("value")
            value = float(close)
            if value > 0:
                completed.append((stamp, value))
        completed.sort(key=lambda item: item[0])
        if len(completed) < 6:
            if diagnostics is not None:
                diagnostics.update({"status": "unavailable", "reason": "insufficient_closed_d1_bars",
                                    "closed_bars": len(completed)})
            return None
        last_stamp, last_close = completed[-1]
        age_days = (moscow_today - last_stamp.astimezone(
            __import__("zoneinfo").ZoneInfo("Europe/Moscow")
        ).date()).days
        if age_days > 4:
            if diagnostics is not None:
                diagnostics.update({"status": "unavailable", "reason": "stale_last_closed_d1_bar",
                                    "age_days": age_days, "last_closed_date": last_stamp.date().isoformat()})
            return None
        reference_close = completed[-6][1]
        change_pct = (last_close / reference_close - 1.0) * 100.0
        if not (-20.0 < change_pct < 20.0):
            if diagnostics is not None:
                diagnostics.update({"status": "unavailable", "reason": "implausible_five_session_change",
                                    "change_5_sessions_pct": round(change_pct, 4)})
            return None
        context = {
            "reliable": True,
            "source": "Finam Trade API",
            "instrument": symbol,
            "timeframe": "D1",
            "last_closed_date": last_stamp.date().isoformat(),
            "age_days": age_days,
            "change_5_sessions_pct": round(change_pct, 4),
        }
        if diagnostics is not None:
            diagnostics.update({"status": "available", "reason": None,
                                "closed_bars": len(completed)})
        return context
    except Exception as exc:
        if diagnostics is not None:
            diagnostics.update({
                "status": "unavailable",
                "reason": f"{type(exc).__name__}: {str(exc)[:180]}",
            })
        return None



def _assess_liquidity(
    quote: dict[str, Any],
    h1_bars: list[dict[str, Any]],
    now: datetime,
) -> dict[str, Any]:
    """Assess spread and recent activity using only completed Finam H1 bars."""
    bid, ask = quote.get("bid"), quote.get("ask")
    try:
        bid_value, ask_value = float(bid), float(ask)
        spread_pct = (
            (ask_value - bid_value) / ((ask_value + bid_value) / 2) * 100
            if bid_value > 0 and ask_value >= bid_value else None
        )
    except (TypeError, ValueError, ZeroDivisionError):
        spread_pct = None

    current = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    volumes: list[tuple[datetime, float]] = []
    for bar in h1_bars:
        try:
            stamp = datetime.fromisoformat(str(bar["timestamp"]).replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if bar.get("is_data_snapshot") is True or stamp + timedelta(hours=1) > current:
                continue
            raw_volume = bar.get("volume")
            if isinstance(raw_volume, dict):
                raw_volume = raw_volume.get("value")
            volume = float(raw_volume)
            if math.isfinite(volume) and volume >= 0:
                volumes.append((stamp, volume))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue

    recent = sorted(volumes, key=lambda item: item[0])[-20:]
    positive = sorted(value for _, value in recent if value > 0)
    active = len(positive)
    checked = len(recent)
    median_positive = (
        positive[len(positive) // 2] if len(positive) % 2
        else (positive[len(positive) // 2 - 1] + positive[len(positive) // 2]) / 2
    ) if positive else None

    reason = None
    confirmed: bool | None = True
    if checked < 10:
        confirmed = None
        reason = "Недостаточно закрытых H1-баров с данными объёма (нужно минимум 10)"
    elif spread_pct is None:
        confirmed = None
        reason = "Нет корректной пары bid/ask для проверки спреда"
    elif spread_pct > 0.50:
        confirmed = False
        reason = f"Спред {spread_pct:.4f}% выше предела 0.50%"
    elif active < max(8, math.ceil(checked * 0.40)):
        confirmed = False
        reason = f"Низкая активность: только {active}/{checked} H1-баров с ненулевым объёмом"
    return {
        "confirmed": confirmed,
        "spread_pct": round(spread_pct, 4) if spread_pct is not None else None,
        "h1_bars_checked": checked,
        "active_h1_bars": active,
        "active_h1_ratio": round(active / checked, 3) if checked else None,
        "median_positive_h1_volume": median_positive,
        "open_interest": quote.get("open_interest"),
        "reason": reason,
    }


def _context_for_direction(context: dict[str, Any] | None, direction: str) -> dict[str, Any]:
    if not isinstance(context, dict) or context.get("reliable") is not True:
        return {}
    change = context.get("change_5_sessions_pct")
    try:
        change_value = float(change)
    except (TypeError, ValueError):
        return {}
    # Flat index movement is neutral, not confirmation.
    aligned = change_value > 0.15 if direction == "LONG" else change_value < -0.15
    opposing = change_value < -0.15 if direction == "LONG" else change_value > 0.15
    return {**context, "aligned": aligned, "opposing": opposing}


def _apply_shadow_evidence_gates(review: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Require independent agent agreement and risk approval, not external publications."""
    result = dict(review)
    reasons = list(result.get("reasons") or [])
    opinions = result.get("opinions") or []
    by_agent = {
        str(item.get("agent")): item
        for item in opinions if isinstance(item, dict)
    }
    analyst_names = ("technical_analyst", "market_context_analyst")
    analyst_support = [
        name for name in analyst_names
        if by_agent.get(name, {}).get("verdict") == "approve"
        and int(by_agent.get(name, {}).get("confidence") or 0) >= 70
    ]
    ai_opinions = [item for name, item in by_agent.items() if name.startswith("ai_reviewer")]
    if any(item.get("verdict") == "approve" and int(item.get("confidence") or 0) >= 70
           for item in ai_opinions):
        analyst_support.append("ai_reviewer")
    risk = by_agent.get("risk_critic", {})
    source = by_agent.get("source_verifier", {})
    if len(analyst_support) < 2:
        reasons.append(
            "Shadow gate: направление должны поддержать минимум два независимых аналитических заключения "
            f"(поддержали: {len(analyst_support)}/3)"
        )
    if risk.get("verdict") != "approve":
        reasons.append("Shadow gate: риск-критик не одобрил план")
    if source.get("verdict") != "approve":
        reasons.append("Shadow gate: не пройдена проверка исходных данных Finam")
    liquidity = by_agent.get("liquidity_analyst", {})
    if liquidity.get("verdict") != "approve":
        reasons.append("Shadow gate: аналитик ликвидности не подтвердил спред и активность H1")
    if (len(analyst_support) < 2 or risk.get("verdict") != "approve"
            or source.get("verdict") != "approve" or liquidity.get("verdict") != "approve"):
        result["status"] = "rejected"
    result["reasons"] = reasons
    result["analyst_support"] = analyst_support
    result["analyst_support_count"] = len(analyst_support)
    result["independent_sources"] = 0
    result["market_context"] = candidate.get("market_context") or {}
    return result


def _scan_one(client: FinamMarketData, instrument: str, now: datetime, market_context: dict[str, Any] | None = None, quote: dict[str, Any] | None = None, h1_bars: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    quote = quote if quote is not None else client.latest_quote(instrument)
    bid, ask = quote.get("bid"), quote.get("ask")
    if bid is None or ask is None or float(bid) <= 0 or float(ask) < float(bid):
        return {"instrument": instrument, "status": "rejected", "reason": "missing_or_invalid_bid_ask"}
    spread_pct = (float(ask) - float(bid)) / ((float(ask) + float(bid)) / 2) * 100
    if spread_pct > 0.50:
        return {"instrument": instrument, "status": "rejected", "reason": "bid_ask_spread_over_0_50_pct",
                "spread_pct": round(spread_pct, 4)}

    h1 = h1_bars if h1_bars is not None else client.historical_bars(instrument, "TIME_FRAME_H1",
                                now - timedelta(days=12), now)
    early_move = analyze_early_move(h1, quote, now=now)
    liquidity = _assess_liquidity(quote, h1, now)
    if liquidity.get("confirmed") is False:
        return {
            "instrument": instrument, "status": "rejected",
            "reason": "liquidity_check_failed", "liquidity_metrics": liquidity,
            "early_move": early_move,
        }
    daily = client.historical_bars(instrument, "TIME_FRAME_D",
                                   now - timedelta(days=100), now)
    candidates = []
    for direction in ("LONG", "SHORT"):
        technical = analyze_technical_confirmation(h1, daily, direction, now=now)
        if not (technical.get("h1_confirmed") and technical.get("trend_confirmed")):
            continue
        plan = build_trade_plan(h1, quote, direction, now=now)
        if not plan.get("available"):
            continue
        # The independent scanner's deterministic score is intentionally
        # transparent: both timeframe confirmations are mandatory; spread and
        # a valid three-target plan are hard gates, not bonus points.
        # This marker only satisfies the existing >=70 approval gate. It is
        # not a signal-quality score; quality-v1 is calculated after review.
        score = 70
        raw_text = (
            f"Independent Finam market scan. Direction: {direction}. "
            f"H1 confirmation: {technical.get('h1_confirmed')}. "
            f"D1 trend confirmation: {technical.get('trend_confirmed')}. "
            f"Bid/ask spread: {spread_pct:.4f}%. "
            f"Finam quote timestamp: {quote.get('observed_at')}. "
            f"Closed H1 candle: {plan.get('last_closed_h1_at')}."
        )
        candidate = {
            "signal_id": f"market-scan:{instrument}:{direction}:{now.strftime('%Y%m%d%H')}",
            "source": "Finam independent market scanner",
            "source_url": "https://api.finam.ru/v1/instruments",
            "published_at": now.isoformat(),
            "collected_at": now.isoformat(),
            "instrument": instrument,
            "direction": direction,
            "horizon": "intraday",
            "timeframe": "H1/D1",
            "entry_text": "",
            "raw_text": raw_text,
            "completeness": 1.0,
            "parse_notes": [],
            "independent_sources": 0,
            "idea_origin": "independent_agent_analysis",
            "technical_confirmation": {
                **technical,
                "liquidity_confirmed": liquidity.get("confirmed"),
                "liquidity_metrics": liquidity,
                "bid_ask_spread_pct": round(spread_pct, 4),
            },
            "trade_plan": plan,
            "filter_result": {"score": score, "decision": "immediate"},
            "review_tier": "primary",
            "market_context": _context_for_direction(market_context, direction),
        }
        candidates.append(candidate)
    if not candidates:
        return {"instrument": instrument, "status": "no_confirmed_setup",
                "spread_pct": round(spread_pct, 4), "early_move": early_move}
    return {"instrument": instrument, "status": "candidates", "candidates": candidates,
            "early_move": early_move}



def _cloudflare_signal_payload(candidate: dict[str, Any], run_url: str) -> dict[str, Any]:
    """Build the Cloudflare gateway payload from a fully approved Finam plan."""
    plan = candidate.get("trade_plan") or {}
    if plan.get("available") is not True:
        raise ValueError("Approved candidate has no available Finam trade plan")
    entry = float(plan["entry"])
    stop = float(plan["stop"])
    targets = [float(value) for value in (plan.get("targets") or [])[:3]]
    if entry <= 0 or stop <= 0 or len(targets) != 3 or any(value <= 0 for value in targets):
        raise ValueError("Approved candidate has incomplete or invalid price levels")
    published_at = str(candidate.get("published_at") or "")
    instrument = str(candidate.get("instrument") or "")
    direction = str(candidate.get("direction") or "")
    if not published_at or not instrument or direction not in {"LONG", "SHORT"}:
        raise ValueError("Approved candidate is missing identity or timestamp")
    identity = f"{instrument}|{direction}|{published_at[:13]}"
    signal_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return {
        "origin": "ai_agents",
        "signal_id": signal_id,
        "source": "Finam independent AI scanner",
        "source_url": run_url,
        "published_at": published_at,
        "collected_at": published_at,
        "instrument": instrument,
        "direction": direction,
        "horizon": candidate.get("horizon") or "intraday",
        "timeframe": "H1/D1",
        "entry_text": f"Finam: {entry:g}",
        "entry_price": entry,
        "stop_price": stop,
        "target_prices": targets,
        "completeness": "Finam quote + closed H1/D1 + agent review",
        "decision": "approved",
    }


def _deliver_approved_signals(
    candidates: list[dict[str, Any]],
    reviews: list[dict[str, Any]],
    secret: str,
    gateway_url: str,
    run_url: str,
) -> list[dict[str, Any]]:
    """Send only approved candidates to the existing Cloudflare Telegram gateway."""
    candidate_by_key = {
        (item.get("instrument"), item.get("direction")): item for item in candidates
    }
    outcomes = []
    for review in reviews:
        if review.get("status") != "approved":
            continue
        key = (review.get("instrument"), review.get("direction"))
        candidate = candidate_by_key.get(key)
        if candidate is None:
            outcomes.append({"instrument": key[0], "direction": key[1],
                             "status": "skipped", "reason": "candidate_not_found"})
            continue
        try:
            payload = _cloudflare_signal_payload(candidate, run_url)
            request = urllib.request.Request(
                gateway_url.rstrip("/") + "/ingest/agent-signal",
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "X-Signal-Ingest-Secret": secret,
                    "User-Agent": "moex-portfolio-system/1.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                result = json.loads(response.read().decode("utf-8"))
            if result.get("ok") and (result.get("delivered") or result.get("duplicate")):
                outcomes.append({
                    "instrument": key[0], "direction": key[1],
                    "status": "duplicate" if result.get("duplicate") else "sent",
                })
            else:
                outcomes.append({
                    "instrument": key[0], "direction": key[1],
                    "status": "failed", "reason": str(result.get("error") or "gateway_rejected")[:160],
                })
        except urllib.error.HTTPError as exc:
            # Capture only the gateway's sanitized JSON error code/message;
            # never log request headers or secrets.
            try:
                error_body = json.loads(exc.read().decode("utf-8"))
                detail = str(error_body.get("code") or error_body.get("error") or "gateway_error")
            except Exception:
                detail = "gateway_error"
            outcomes.append({
                "instrument": key[0], "direction": key[1],
                "status": "failed",
                "reason": f"gateway_http_{exc.code}:{detail}"[:160],
            })
        except Exception as exc:
            outcomes.append({
                "instrument": key[0], "direction": key[1],
                "status": "failed", "reason": type(exc).__name__,
            })
    return outcomes

def run(output_path: Path) -> dict[str, Any]:
    run_started = perf_counter()
    stage_timings: dict[str, float] = {}

    def finish_stage(name: str, started: float, detail: str = "") -> None:
        elapsed = round(perf_counter() - started, 2)
        stage_timings[name] = elapsed
        suffix = f" | {detail}" if detail else ""
        print(f"[scan-progress] {name}: {elapsed:.2f}s{suffix}", flush=True)

    now = _now_utc()
    print("[scan-progress] loading Finam instrument catalogue", flush=True)
    stage_started = perf_counter()
    client = FinamMarketData()
    universe = _candidate_universe(client)
    finish_stage("universe_catalogue", stage_started, f"instruments={len(universe)}")
    universe_diagnostics = getattr(client, "_universe_diagnostics", {})
    futures_symbols = set(universe_diagnostics.get("futures_symbols") or [])
    stock_symbols = [symbol for symbol in universe if symbol not in futures_symbols]
    market_context_diagnostics: dict[str, Any] = {}
    stage_started = perf_counter()
    market_context = _fetch_finam_imoex_context(client, now, market_context_diagnostics)
    finish_stage("imoex_context", stage_started, f"available={bool(market_context and market_context.get('reliable'))}")
    results: list[dict[str, Any]] = []
    # Keep one HTTP session per worker thread and reuse the run's verified
    # catalogue + bearer token. A new client per symbol caused hundreds of
    # redundant /v1/sessions requests.
    worker_state = local()

    def get_worker_client() -> FinamMarketData:
        worker_client = getattr(worker_state, "client", None)
        if worker_client is None:
            worker_client = FinamMarketData()
            _prime_worker_asset_directory(worker_client, client)
            worker_state.client = worker_client
        return worker_client

    # Stage 1: quote a rotating, MIC-stratified sample. Finam's catalogue has
    # no liquidity/expiry fields and REST exposes one quote per symbol, so
    # querying the entire 68k universe cannot fit the API rate limit or job budget.
    # Rotation keeps every active market in scope over successive runs; all
    # existing quote, expiry, H1/D1 and agent gates remain mandatory.
    moex_started = perf_counter()
    moex_discovery = fetch_moex_volatility_leaders(
        share_limit=MAX_SHARE_QUOTES_PER_RUN,
        futures_limit=MAX_FUTURE_QUOTES_PER_RUN,
    )
    moex_share_priorities = map_moex_leaders_to_finam(
        moex_discovery.get("shares", {}).get("leaders", []),
        client._assets_metadata or [],
        "shares",
    )
    moex_future_priorities = map_moex_leaders_to_finam(
        moex_discovery.get("futures", {}).get("leaders", []),
        client._assets_metadata or [],
        "futures",
    )
    finish_stage(
        "moex_iss_volatility_discovery",
        moex_started,
        f"status={moex_discovery.get('status')}; matched_shares={len(moex_share_priorities)}; matched_futures={len(moex_future_priorities)}",
    )
    sampled_futures = prioritize_rotating_sample(
        _rotating_market_sample(
            futures_symbols, MAX_FUTURE_QUOTES_PER_RUN, now, "futures"
        ),
        [symbol for symbol in moex_future_priorities if symbol in futures_symbols],
        MAX_FUTURE_QUOTES_PER_RUN,
    )
    sampled_shares = prioritize_rotating_sample(
        _rotating_market_sample(
            stock_symbols, MAX_SHARE_QUOTES_PER_RUN, now, "shares"
        ),
        [symbol for symbol in moex_share_priorities if symbol in stock_symbols],
        MAX_SHARE_QUOTES_PER_RUN,
    )
    universe_diagnostics["moex_iss_volatility_discovery"] = {
        "status": moex_discovery.get("status"),
        "shares_status": moex_discovery.get("shares", {}).get("status", "available"),
        "shares_error": moex_discovery.get("shares", {}).get("reason"),
        "futures_status": moex_discovery.get("futures", {}).get("status", "available"),
        "futures_error": moex_discovery.get("futures", {}).get("reason"),
        "share_leaders_returned": moex_discovery.get("shares", {}).get("returned", 0),
        "futures_leaders_returned": moex_discovery.get("futures", {}).get("returned", 0),
        "share_symbols_matched_to_finam": len(moex_share_priorities),
        "future_symbols_matched_to_finam": len(moex_future_priorities),
        "share_symbols_prioritized_this_run": sum(
            symbol in sampled_shares for symbol in moex_share_priorities
        ),
        "future_symbols_prioritized_this_run": sum(
            symbol in sampled_futures for symbol in moex_future_priorities
        ),
        "share_top_leaders": moex_discovery.get("shares", {}).get("leaders", [])[:10],
        "future_top_leaders": moex_discovery.get("futures", {}).get("leaders", [])[:10],
        "fallback": "existing rotating Finam sample retained; MOEX failure does not alter eligibility or reject candidates",
    }
    universe_diagnostics["quote_rotation"] = {
        "slot_seconds": QUOTE_ROTATION_SLOT_SECONDS,
        "slot": int(now.timestamp() // QUOTE_ROTATION_SLOT_SECONDS),
        "future_universe": len(futures_symbols),
        "future_quotes_this_run": len(sampled_futures),
        "future_quote_limit": MAX_FUTURE_QUOTES_PER_RUN,
        "share_universe": len(stock_symbols),
        "share_quotes_this_run": len(sampled_shares),
        "share_quote_limit": MAX_SHARE_QUOTES_PER_RUN,
        "selection": "deterministic MIC-stratified rotation; all markets retained across runs",
    }
    future_quotes: dict[str, dict[str, Any]] = {}
    share_quotes: dict[str, dict[str, Any]] = {}
    share_quote_spreads: dict[str, float] = {}
    quote_errors: list[dict[str, Any]] = []
    quote_data_rejections: dict[str, int] = {"missing_or_invalid_bid": 0, "missing_or_invalid_ask": 0, "invalid_bid_ask_order": 0, "spread_over_limit": 0, "missing_or_invalid_open_interest": 0}

    # Finam documents a shared 200-requests/minute REST limit. Two workers
    # without a shared pacer can burst above that limit even when average
    # throughput looks acceptable. Pace quote request starts globally at
    # 0.34s (~176/min), leaving headroom for catalogue/history/metadata calls.
    quote_pacer_lock = Lock()
    quote_next_request_at = [0.0]
    quote_request_spacing_seconds = 0.34
    quote_latency_lock = Lock()
    quote_request_latencies: list[dict[str, Any]] = []

    def quote_worker(symbol: str) -> tuple[str, dict[str, Any]]:
        _pace_request_start(
            quote_pacer_lock, quote_next_request_at, quote_request_spacing_seconds
        )
        request_started = perf_counter()
        try:
            quote = get_worker_client().latest_quote(symbol)
            elapsed = round(perf_counter() - request_started, 4)
            with quote_latency_lock:
                quote_request_latencies.append({
                    "instrument": symbol, "status": "success",
                    "elapsed_seconds": elapsed,
                })
            return symbol, quote
        except Exception as exc:
            elapsed = round(perf_counter() - request_started, 4)
            with quote_latency_lock:
                quote_request_latencies.append({
                    "instrument": symbol, "status": "error",
                    "http_status": _http_status_from_exception(exc),
                    "error_type": type(exc).__name__,
                    "elapsed_seconds": elapsed,
                })
            raise

    stage_started = perf_counter()
    quote_completed = 0
    quote_total = len(sampled_shares) + len(sampled_futures)
    print(f"[scan-progress] fetching quotes: {quote_total} sampled instruments (shares={len(sampled_shares)}, futures={len(sampled_futures)}), workers=2", flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        quote_jobs = {pool.submit(quote_worker, symbol): symbol for symbol in sampled_shares + sampled_futures}
        for future in as_completed(quote_jobs):
            quote_completed += 1
            if quote_completed % 25 == 0 or quote_completed == quote_total:
                print(f"[scan-progress] quotes completed: {quote_completed}/{quote_total}", flush=True)
            symbol = quote_jobs[future]
            try:
                _, quote = future.result()
                bid_value = _positive_finite_quote_number(quote.get("bid"))
                ask_value = _positive_finite_quote_number(quote.get("ask"))
                if bid_value is None:
                    quote_data_rejections["missing_or_invalid_bid"] += 1
                    continue
                if ask_value is None:
                    quote_data_rejections["missing_or_invalid_ask"] += 1
                    continue
                if ask_value < bid_value:
                    quote_data_rejections["invalid_bid_ask_order"] += 1
                    continue
                spread = (ask_value - bid_value) / ((ask_value + bid_value) / 2) * 100
                if spread > 0.50:
                    quote_data_rejections["spread_over_limit"] += 1
                    continue
                if symbol in futures_symbols:
                    oi = _positive_finite_quote_number(quote.get("open_interest"))
                    if oi is None:
                        quote_data_rejections["missing_or_invalid_open_interest"] += 1
                        continue
                    future_quotes[symbol] = quote
                else:
                    share_quotes[symbol] = quote
                    share_quote_spreads[symbol] = spread
            except Exception as exc:
                http_status = _http_status_from_exception(exc)
                quote_errors.append({
                    "instrument": symbol, "status": "error",
                    "error_type": type(exc).__name__,
                    "http_status": int(http_status) if http_status is not None else None,
                    "reason": f"{type(exc).__name__}: {str(exc)[:200]}",
                })

    finish_stage("quote_prefilter", stage_started, f"completed={quote_completed}/{quote_total}; shares={len(share_quotes)}; futures={len(future_quotes)}; errors={len(quote_errors)}; global_request_spacing={quote_request_spacing_seconds:.2f}s")

    latency_values = sorted(item["elapsed_seconds"] for item in quote_request_latencies)
    latency_count = len(latency_values)
    quote_latency_diagnostics = {
        "requests_measured": latency_count,
        "successes": sum(item["status"] == "success" for item in quote_request_latencies),
        "errors": sum(item["status"] == "error" for item in quote_request_latencies),
        "min_seconds": latency_values[0] if latency_values else None,
        "median_seconds": round(median(latency_values), 4) if latency_values else None,
        "p95_seconds": (
            latency_values[min(latency_count - 1, max(0, int((latency_count * 0.95) - 1)))]
            if latency_values else None
        ),
        "max_seconds": latency_values[-1] if latency_values else None,
        "samples": quote_request_latencies[:30],
        "note": "Elapsed time includes Finam HTTP retries but excludes the global pacing wait.",
    }

    ranked_futures = sorted(
        future_quotes,
        key=lambda symbol: (float(future_quotes[symbol]["open_interest"]), symbol),
        reverse=True,
    )
    stage_started = perf_counter()
    selected_futures, future_metadata_diagnostics = _validate_future_candidates(
        client, ranked_futures, future_quotes,
        detail_fetcher=lambda symbol: get_worker_client().asset_details(symbol),
    )
    finish_stage("future_metadata_validation", stage_started,
                 f"checked={future_metadata_diagnostics['details_checked']}; accepted={len(selected_futures)}")
    universe_diagnostics["future_metadata_validation"] = future_metadata_diagnostics
    skipped_futures = len(futures_symbols) - len(selected_futures)

    # Cheap quote-only shortlist first: retain the tightest-spread shares for H1.
    # H1 activity then ranks that bounded set; the original liquidity gate remains hard.
    ranked_quote_shares = sorted(
        share_quotes,
        key=lambda symbol: (share_quote_spreads[symbol], symbol),
    )
    h1_prefilter_shares = ranked_quote_shares[:MAX_SHARES_FOR_H1_PREFILTER]
    shares_skipped_before_h1 = len(share_quotes) - len(h1_prefilter_shares)

    # Shares: use median closed-H1 volume times latest price as a turnover proxy. Fetch H1 once,
    # preserve the same hard liquidity gate, then fetch D1 only for top names.
    share_h1: dict[str, list[dict[str, Any]]] = {}
    share_liquidity: dict[str, dict[str, Any]] = {}

    def share_history_worker(symbol: str) -> tuple[str, list[dict[str, Any]]]:
        bars = get_worker_client().historical_bars(
            symbol, "TIME_FRAME_H1", now - timedelta(days=12), now
        )
        return symbol, bars

    stage_started = perf_counter()
    h1_completed = 0
    print(f"[scan-progress] fetching H1 history: {len(h1_prefilter_shares)} shares, workers=2", flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        history_jobs = {pool.submit(share_history_worker, symbol): symbol for symbol in h1_prefilter_shares}
        for future in as_completed(history_jobs):
            h1_completed += 1
            if h1_completed % 10 == 0 or h1_completed == len(history_jobs):
                print(f"[scan-progress] H1 completed: {h1_completed}/{len(history_jobs)}", flush=True)
            symbol = history_jobs[future]
            try:
                _, bars = future.result()
                metrics = _assess_liquidity(share_quotes[symbol], bars, now)
                if metrics.get("confirmed") is True:
                    share_h1[symbol] = bars
                    share_liquidity[symbol] = metrics
                else:
                    results.append({"instrument": symbol, "status": "rejected",
                                    "reason": "liquidity_check_failed",
                                    "liquidity_metrics": metrics})
            except Exception as exc:
                results.append({"instrument": symbol, "status": "error",
                                "reason": f"{type(exc).__name__}: {str(exc)[:200]}"})

    finish_stage("share_h1_prefilter", stage_started, f"completed={h1_completed}/{len(h1_prefilter_shares)}; passed={len(share_h1)}")

    ranked_shares = sorted(
        share_h1,
        key=lambda symbol: (
            float(share_liquidity[symbol].get("median_positive_h1_volume") or 0)
            * float(share_quotes[symbol].get("price") or 0),
            float(share_liquidity[symbol].get("active_h1_ratio") or 0),
            symbol,
        ),
        reverse=True,
    )
    selected_shares = ranked_shares[:MAX_SHARES_TO_SCAN]
    skipped_shares = len(stock_symbols) - len(selected_shares)

    scan_symbols = selected_shares + selected_futures

    def worker(symbol: str) -> dict[str, Any]:
        quote = future_quotes.get(symbol) or share_quotes.get(symbol)
        h1_bars = share_h1.get(symbol)
        return _scan_one(get_worker_client(), symbol, now, market_context,
                         quote=quote, h1_bars=h1_bars)

    # D1 history and technical analysis are limited to the most liquid shares
    # and futures; all original quality gates remain mandatory.
    stage_started = perf_counter()
    detailed_completed = 0
    print(f"[scan-progress] detailed H1/D1 analysis: {len(scan_symbols)} instruments, workers=2", flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {pool.submit(worker, symbol): symbol for symbol in scan_symbols}
        for future in as_completed(jobs):
            detailed_completed += 1
            if detailed_completed % 10 == 0 or detailed_completed == len(jobs):
                print(f"[scan-progress] detailed analysis completed: {detailed_completed}/{len(jobs)}", flush=True)
            symbol = jobs[future]
            try:
                results.append(future.result())
            except Exception as exc:
                results.append({"instrument": symbol, "status": "error",
                                "reason": f"{type(exc).__name__}: {str(exc)[:200]}"})
    results.extend(quote_errors)
    finish_stage("detailed_h1_d1_analysis", stage_started, f"completed={detailed_completed}/{len(scan_symbols)}")

    early_move_stage_order = {"TRIGGER": 3, "READY": 2, "EARLY": 1}
    early_move_signals = [
        {
            "instrument": item.get("instrument"),
            **item["early_move"],
        }
        for item in results
        if isinstance(item.get("early_move"), dict)
        and item["early_move"].get("status") == "detected"
    ]
    early_move_signals.sort(
        key=lambda item: (
            early_move_stage_order.get(str(item.get("stage")), 0),
            int(item.get("score") or 0),
            str(item.get("instrument") or ""),
        ),
        reverse=True,
    )
    early_move_summary = {
        "enabled": True,
        "mode": "report_only_no_extra_market_data_requests",
        "instruments_evaluated": sum(
            isinstance(item.get("early_move"), dict)
            and item["early_move"].get("status") in {"detected", "no_setup"}
            for item in results
        ),
        "detected": len(early_move_signals),
        "stage_counts": {
            stage: sum(item.get("stage") == stage for item in early_move_signals)
            for stage in ("EARLY", "READY", "TRIGGER")
        },
        "signals": early_move_signals[:30],
        "note": "Radar uses only H1 bars and Finam quotes already fetched by the independent scanner; it does not create approved trade signals.",
    }

    candidates = [
        candidate
        for item in results if item.get("status") == "candidates"
        for candidate in item.get("candidates", [])
    ]
    candidates.sort(key=lambda item: (
        float((item.get("trade_plan") or {}).get("reward_risk", [0, 0, 0])[2]),
        str(item.get("instrument")),
    ), reverse=True)
    candidates = candidates[:MAX_AI_REVIEWS]

    primary = GroqReviewer() if os.getenv("GROQ_API_KEY") else None
    fallback = GigaChatReviewer() if os.getenv("GIGACHAT_CREDENTIALS") else None
    reviewer = FallbackAIReviewer(primary=primary, fallback=fallback) if (primary or fallback) else None
    reviewed = []
    stage_started = perf_counter()
    if reviewer:
        print(f"[scan-progress] AI review: {len(candidates)} candidates", flush=True)
        for candidate in candidates:
            decision = review_candidate(candidate, reviewer)
            review = {
                "instrument": candidate["instrument"],
                "direction": candidate["direction"],
                "status": decision.status,
                "filter_score": decision.score,
                "filter_score_meaning": "Approval-gate marker only; threshold is unchanged at 70. Not signal quality or win probability.",
                "consensus": decision.consensus,
                "reasons": list(decision.reasons),
                "opinions": [op.__dict__ for op in decision.opinions],
                "trade_plan": candidate["trade_plan"],
                "source": candidate["source"],
            }
            gated_review = _apply_shadow_evidence_gates(review, candidate)
            quality = calculate_signal_quality_score(candidate, gated_review)
            gated_review["quality_score"] = quality["score"]
            gated_review["quality_score_version"] = quality["version"]
            gated_review["quality_score_components"] = quality["components"]
            gated_review["quality_score_meaning"] = quality["meaning"]
            gated_review["ai_confidence"] = next(
                (int(op.get("confidence") or 0) for op in review["opinions"]
                 if str(op.get("agent") or "").startswith("ai_reviewer")), None
            )
            reviewed.append(gated_review)
    finish_stage("ai_review", stage_started, f"reviewed={len(reviewed)}")

    gateway_secret = os.getenv("CLOUDFLARE_SIGNAL_INGEST_SECRET", "").strip()
    gateway_url = os.getenv(
        "CLOUDFLARE_SIGNAL_GATEWAY_URL",
        "https://moex-finam-manual-execution.vkazarin763.workers.dev",
    ).strip()
    run_url = (
        f"{os.getenv('GITHUB_SERVER_URL', 'https://github.com')}/"
        f"{os.getenv('GITHUB_REPOSITORY', 'vkazarin763-cloud/moex-portfolio-system')}/"
        f"actions/runs/{os.getenv('GITHUB_RUN_ID', 'local')}"
    )
    telegram_delivery = (
        _deliver_approved_signals(candidates, reviewed, gateway_secret, gateway_url, run_url)
        if gateway_secret else []
    )

    # Preserve HTTP status codes separately: HTTP 429 is the Finam rate-limit
    # signal, while 404 and other HTTP failures must not be conflated with it.
    quote_http_status_counts: dict[str, int] = {}
    for item in quote_errors:
        status = item.get("http_status")
        if status is not None:
            key = str(status)
            quote_http_status_counts[key] = quote_http_status_counts.get(key, 0) + 1
    quote_http_diagnostics = _quote_http_diagnostics(quote_errors)

    # Error categories are included in the shadow report for scan diagnostics.
    error_reasons: dict[str, int] = {}
    error_samples: list[dict[str, str]] = []
    for item in results:
        if item.get("status") == "error":
            full_reason = str(item.get("reason") or "unknown")
            reason = full_reason.split(":", 1)[0][:100]
            error_reasons[reason] = error_reasons.get(reason, 0) + 1
            if len(error_samples) < 25:
                error_samples.append({
                    "instrument": str(item.get("instrument") or "")[:80],
                    "reason": full_reason[:500],
                })

    summary = {
        "mode": "independent_market_scan_shadow_only",
        "created_at": now.isoformat(),
        "total_runtime_seconds": round(perf_counter() - run_started, 2),
        "stage_timings_seconds": stage_timings,
        "scope": "MOEX stocks and Finam-listed futures; options excluded; broad-market context from Finam IMOEX D1 candles",
        "market_context_available": bool(market_context and market_context.get("reliable") is True),
        "market_context_source": "Finam IMOEX D1" if market_context else None,
        "market_context_diagnostics": market_context_diagnostics,
        "early_move_radar": early_move_summary,
        "universe_total": len(universe),
        "instruments_selected_for_scan": len(scan_symbols),
        "shares_in_full_universe": len(stock_symbols),
        "shares_quoted_this_run": len(sampled_shares),
        "shares_with_valid_quote_and_spread": len(share_quotes),
        "shares_selected_for_h1_prefilter": len(h1_prefilter_shares),
        "shares_skipped_before_h1": shares_skipped_before_h1,
        "shares_h1_prefilter_limit": MAX_SHARES_FOR_H1_PREFILTER,
        "shares_passed_h1_liquidity": len(share_h1),
        "shares_selected_by_h1_activity": len(selected_shares),
        "shares_skipped_before_d1": skipped_shares,
        "shares_selection_limit": MAX_SHARES_TO_SCAN,
        "futures_in_full_universe": len(futures_symbols),
        "futures_quoted_this_run": len(sampled_futures),
        "futures_quote_prefiltered": len(future_quotes),
        "futures_selected_by_open_interest": len(selected_futures),
        "futures_skipped_before_history": skipped_futures,
        "futures_selection_limit": MAX_FUTURES_TO_SCAN,
        "universe_diagnostics": universe_diagnostics,
        "instruments_scanned": sum(item.get("status") != "error" for item in results),
        "instrument_errors": sum(item.get("status") == "error" for item in results),
        "quote_data_rejections": quote_data_rejections,
        "quote_request_latency": quote_latency_diagnostics,
        "finam_catalogue_load": getattr(client, "_assets_load_diagnostics", {}),
        "quote_http_status_counts": dict(sorted(quote_http_status_counts.items())),
        "quote_http_429_count": quote_http_status_counts.get("429", 0),
        **quote_http_diagnostics,
        "instrument_error_reasons": dict(sorted(error_reasons.items(), key=lambda pair: pair[1], reverse=True)),
        "instrument_error_samples": error_samples,
        "technical_candidates": len([
            candidate for item in results if item.get("status") == "candidates"
            for candidate in item.get("candidates", [])
        ]),
        "ai_reviewed": len(reviewed),
        "ai_approved": sum(item["status"] == "approved" for item in reviewed),
        "ai_rejected": sum(item["status"] != "approved" for item in reviewed),
        "delivery_enabled": bool(gateway_secret),
        "telegram_gateway": "Cloudflare Worker" if gateway_secret else "not_configured",
        "telegram_delivery": telegram_delivery,
        "telegram_sent": sum(item["status"] == "sent" for item in telegram_delivery),
        "telegram_duplicates": sum(item["status"] == "duplicate" for item in telegram_delivery),
        "telegram_failed": sum(item["status"] == "failed" for item in telegram_delivery),
        "real_orders_enabled": False,
        "token_usage": {
            "groq": getattr(primary, "usage_events", []) if primary else [],
            "gigachat": getattr(fallback, "usage_events", []) if fallback else [],
        },
        "results": results,
        "agent_reviews": reviewed,
    }
    output_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[scan-progress] total_runtime: {summary['total_runtime_seconds']:.2f}s", flush=True)
    print(json.dumps({key: value for key, value in summary.items()
                      if key not in {"results", "agent_reviews", "token_usage"}},
                     ensure_ascii=False))
    return summary


def main() -> None:
    run(Path(os.getenv("MARKET_SCAN_OUTPUT", "market-scan-shadow.json")))


if __name__ == "__main__":
    main()
