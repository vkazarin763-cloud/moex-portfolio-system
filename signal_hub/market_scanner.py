from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .agents.core import review_candidate
from .agents.gigachat import GigaChatReviewer
from .agents.groq import GroqReviewer
from .agents.providers import FallbackAIReviewer
from .finam_marketdata import FinamMarketData
from .technical_confirmation import analyze_technical_confirmation
from .trade_planner import build_trade_plan

# A deliberately bounded starter universe of liquid MOEX shares. Every symbol
# is still resolved against Finam's active catalogue before it is queried.
STOCK_WATCHLIST = (
    "SBER", "LKOH", "GAZP", "ROSN", "TATN", "NVTK", "GMKN", "YDEX",
    "OZON", "X5", "MOEX", "MTSS", "ALRS", "CHMF", "NLMK", "MAGN",
    "PLZL", "SNGS", "SNGSP", "VTBR", "AFLT", "IRAO", "HYDR", "PHOR",
    "TRNFP", "RUAL", "FLOT", "CBOM", "PIKK", "SMLT",
)
MAX_FUTURES = 12
MAX_AI_REVIEWS = 8


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _prime_worker_asset_directory(worker: FinamMarketData, catalogue: FinamMarketData) -> None:
    """Reuse the run's verified symbol map without sharing HTTP sessions."""
    if catalogue._assets_by_ticker is None:
        raise RuntimeError("Finam asset catalogue must be loaded before starting workers")
    worker._assets_by_ticker = dict(catalogue._assets_by_ticker)
    worker._assets_metadata = list(catalogue._assets_metadata or [])


def _candidate_universe(client: FinamMarketData) -> list[str]:
    client._load_assets()
    symbols: list[str] = []
    for ticker in STOCK_WATCHLIST:
        try:
            symbols.append(client.resolve_symbol(ticker))
        except LookupError:
            continue

    # Use only active contracts explicitly classified by Finam as futures.
    # Limit the first shadow experiment; do not infer or manufacture tickers.
    futures = []
    for asset in client._assets_metadata or []:
        mic = str(asset.get("mic") or "").upper()
        kind = str(asset.get("type") or "").lower()
        if mic not in {"RTSX", "RUSX"} or not (
            "future" in kind or asset.get("future_details")
        ):
            continue
        ticker = str(asset.get("ticker") or "").strip().upper()
        if ticker:
            futures.append(f"{ticker}@{mic}")
    for symbol in sorted(set(futures))[:MAX_FUTURES]:
        try:
            symbols.append(client.resolve_symbol(symbol))
        except LookupError:
            continue
    return list(dict.fromkeys(symbols))



def _fetch_imoex_context(now: datetime) -> dict[str, Any] | None:
    """Fetch a broad-market trend from MOEX ISS index candles (public, delayed feed).

    This is market context, not a second independent trading-idea source.
    Only completed daily candles are considered; stale or malformed data fails closed.
    """
    current = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    moscow_today = current.astimezone(__import__("zoneinfo").ZoneInfo("Europe/Moscow")).date()
    params = urlencode({"interval": 24, "from": (moscow_today - timedelta(days=30)).isoformat(),
                        "limit": 20, "iss.meta": "off"})
    url = ("https://iss.moex.com/iss/engines/stock/markets/index/"
           f"securities/IMOEX/candles.json?{params}")
    request = Request(url, headers={"User-Agent": "moex-portfolio-system/1.0",
                                    "Accept": "application/json"})
    try:
        with urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
        block = payload.get("candles") or {}
        columns = block.get("columns") or []
        rows = block.get("data") or []
        close_idx = columns.index("close")
        begin_idx = columns.index("begin")
        completed = []
        for row in rows:
            stamp = datetime.fromisoformat(str(row[begin_idx]).replace("Z", "+00:00"))
            candle_date = stamp.date()
            if candle_date >= moscow_today:
                continue
            close = float(row[close_idx])
            if close > 0:
                completed.append((candle_date, close))
        completed.sort(key=lambda item: item[0])
        if len(completed) < 6:
            return None
        last_date, last_close = completed[-1]
        age_days = (moscow_today - last_date).days
        if age_days > 4:
            return None
        reference_close = completed[-6][1]
        change_pct = (last_close / reference_close - 1.0) * 100.0
        if not (-20.0 < change_pct < 20.0):
            return None
        return {
            "reliable": True,
            "source": "MOEX ISS",
            "instrument": "IMOEX",
            "timeframe": "D1",
            "last_closed_date": last_date.isoformat(),
            "age_days": age_days,
            "change_5_sessions_pct": round(change_pct, 4),
        }
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError, IndexError):
        return None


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
    """Require external idea corroboration and reliable broad-market context for scanner approval."""
    result = dict(review)
    reasons = list(result.get("reasons") or [])
    source_count = candidate.get("independent_sources", 0)
    try:
        source_count = int(source_count)
    except (TypeError, ValueError):
        source_count = 0
    context = candidate.get("market_context") or {}
    if source_count < 2:
        reasons.append(
            f"Shadow gate: нет двух независимых внешних источников торговой идеи "
            f"(подтверждено: {source_count})"
        )
    if not isinstance(context, dict) or context.get("reliable") is not True:
        reasons.append("Shadow gate: нет свежего подтверждённого контекста IMOEX из MOEX ISS")
    elif context.get("aligned") is not True:
        reasons.append("Shadow gate: динамика IMOEX не подтверждает направление идеи")
    if source_count < 2 or not isinstance(context, dict) or context.get("reliable") is not True or context.get("aligned") is not True:
        result["status"] = "rejected"
    result["reasons"] = reasons
    result["independent_sources"] = source_count
    result["market_context"] = context
    return result

def _scan_one(client: FinamMarketData, instrument: str, now: datetime, market_context: dict[str, Any] | None = None) -> dict[str, Any]:
    quote = client.latest_quote(instrument)
    bid, ask = quote.get("bid"), quote.get("ask")
    if bid is None or ask is None or float(bid) <= 0 or float(ask) < float(bid):
        return {"instrument": instrument, "status": "rejected", "reason": "missing_or_invalid_bid_ask"}
    spread_pct = (float(ask) - float(bid)) / ((float(ask) + float(bid)) / 2) * 100
    if spread_pct > 0.50:
        return {"instrument": instrument, "status": "rejected", "reason": "bid_ask_spread_over_0_50_pct",
                "spread_pct": round(spread_pct, 4)}

    h1 = client.historical_bars(instrument, "TIME_FRAME_H1",
                                now - timedelta(days=12), now)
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
        score = 72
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
            "technical_confirmation": {
                **technical,
                "liquidity_confirmed": None,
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
                "spread_pct": round(spread_pct, 4)}
    return {"instrument": instrument, "status": "candidates", "candidates": candidates}


def run(output_path: Path) -> dict[str, Any]:
    now = _now_utc()
    client = FinamMarketData()
    universe = _candidate_universe(client)
    market_context = _fetch_imoex_context(now)
    results: list[dict[str, Any]] = []
    # Each worker gets its own authenticated HTTP session, but reuses the
    # already-loaded verified catalogue. Reloading /v1/assets per worker
    # caused Finam HTTP 429 responses and prevented most of the universe scan.
    def worker(symbol: str) -> dict[str, Any]:
        worker_client = FinamMarketData()
        _prime_worker_asset_directory(worker_client, client)
        return _scan_one(worker_client, symbol, now, market_context)

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(worker, symbol): symbol for symbol in universe}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:
                results.append({"instrument": symbol, "status": "error",
                                "reason": f"{type(exc).__name__}: {str(exc)[:200]}"})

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
    if reviewer:
        for candidate in candidates:
            decision = review_candidate(candidate, reviewer)
            review = {
                "instrument": candidate["instrument"],
                "direction": candidate["direction"],
                "status": decision.status,
                "score": decision.score,
                "consensus": decision.consensus,
                "reasons": list(decision.reasons),
                "opinions": [op.__dict__ for op in decision.opinions],
                "trade_plan": candidate["trade_plan"],
                "source": candidate["source"],
            }
            reviewed.append(_apply_shadow_evidence_gates(review, candidate))

    summary = {
        "mode": "independent_market_scan_shadow_only",
        "created_at": now.isoformat(),
        "scope": "MOEX stocks and Finam-listed futures; options excluded; broad-market context from public MOEX ISS IMOEX daily candles",
        "market_context_available": bool(market_context and market_context.get("reliable") is True),
        "market_context_source": "MOEX ISS IMOEX D1" if market_context else None,
        "universe_total": len(universe),
        "instruments_scanned": sum(item.get("status") != "error" for item in results),
        "instrument_errors": sum(item.get("status") == "error" for item in results),
        "technical_candidates": len([
            candidate for item in results if item.get("status") == "candidates"
            for candidate in item.get("candidates", [])
        ]),
        "ai_reviewed": len(reviewed),
        "ai_approved": sum(item["status"] == "approved" for item in reviewed),
        "ai_rejected": sum(item["status"] != "approved" for item in reviewed),
        "delivery_enabled": False,
        "real_orders_enabled": False,
        "token_usage": {
            "groq": getattr(primary, "usage_events", []) if primary else [],
            "gigachat": getattr(fallback, "usage_events", []) if fallback else [],
        },
        "results": results,
        "agent_reviews": reviewed,
    }
    output_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in summary.items()
                      if key not in {"results", "agent_reviews", "token_usage"}},
                     ensure_ascii=False))
    return summary


def main() -> None:
    run(Path(os.getenv("MARKET_SCAN_OUTPUT", "market-scan-shadow.json")))


if __name__ == "__main__":
    main()
