from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote

from signal_hub.agents.core import review_candidate
from signal_hub.agents.gigachat import GigaChatReviewer
from signal_hub.agents.groq import GroqReviewer
from signal_hub.agents.providers import FallbackAIReviewer


def _build_review_input(candidate: dict[str, Any], created_at: str) -> dict[str, Any]:
    symbol = str(candidate.get("symbol") or "")
    raw_text = (
        "Независимый технический сетап сформирован сканером по данным Finam. "
        f"Инструмент: {symbol}; направление: {candidate.get('direction')}; "
        f"триггер: {candidate.get('trigger')}; "
        f"изменение D1 за пять сессий: {candidate.get('daily_momentum_pct')}%; "
        f"объём к среднему D1: {candidate.get('volume_ratio_20d')}; "
        f"последняя закрытая H1: {candidate.get('last_h1_at')}; "
        f"последняя закрытая D1: {candidate.get('last_d1_at')}."
    )
    return {
        "source": "Finam market data / independent scanner",
        "source_url": f"https://api.finam.ru/v1/instruments/{quote(symbol, safe='')}/bars",
        "published_at": created_at,
        "instrument": symbol,
        "direction": candidate.get("direction"),
        "horizon": "intraday",
        "raw_text": raw_text,
        "trade_plan": candidate.get("trade_plan") or {"available": False},
        "technical_confirmation": candidate.get("technical_confirmation") or {},
        "independent_sources": 1,
        "idea_origin": "independent_agent_analysis",
        "filter_result": {"score": 0},
        "review_tier": "primary",
    }


def _make_reviewer() -> FallbackAIReviewer | None:
    primary = GroqReviewer() if os.getenv("GROQ_API_KEY", "").strip() else None
    fallback = GigaChatReviewer() if os.getenv("GIGACHAT_CREDENTIALS", "").strip() else None
    if primary is None and fallback is None:
        return None
    return FallbackAIReviewer(primary, fallback)


def _usage(reviewer: FallbackAIReviewer | None) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if reviewer is None:
        return result
    for name, provider in (("groq", getattr(reviewer, "primary", None)), ("gigachat", getattr(reviewer, "fallback", None))):
        events = getattr(provider, "usage_events", []) if provider is not None else []
        result[name] = {
            "requests": len(events),
            "prompt_tokens": sum(int(x.get("prompt_tokens") or 0) for x in events),
            "completion_tokens": sum(int(x.get("completion_tokens") or 0) for x in events),
            "total_tokens": sum(int(x.get("total_tokens") or 0) for x in events),
            "usage_missing_requests": sum(x.get("total_tokens") is None for x in events),
        }
    return result


def review_candidates(history: dict[str, Any], *, reviewer=None,
                      max_reviews: int | None = None) -> dict[str, Any]:
    """Run deterministic agent roles plus Groq primary / GigaChat fallback.

    Only candidates with a fresh two-sided quote, valid ATR plan, and measured
    spread/H1 activity reach AI. Decisions are recorded in the existing JSONB
    candidate payload; no new database table or execution side effect is used.
    """
    if reviewer is None:
        reviewer = _make_reviewer()
    try:
        limit = max_reviews if max_reviews is not None else int(
            os.getenv("RESEARCH_AGENT_MAX_REVIEWS_PER_RUN", "3")
        )
    except (TypeError, ValueError):
        limit = 3
    limit = max(0, min(10, int(limit or 0)))

    candidates = history.get("candidates") or []
    summary = {
        "status": "skipped_no_ai_provider" if reviewer is None else "completed",
        "provider_configured": reviewer is not None,
        "primary_provider": "groq" if reviewer and getattr(reviewer, "primary", None) else None,
        "fallback_provider": "gigachat" if reviewer and getattr(reviewer, "fallback", None) else None,
        "review_limit": limit,
        "reviewed": 0,
        "approved": 0,
        "rejected": 0,
        "blocked_before_ai": 0,
        "deferred": 0,
        "token_usage": {},
        "real_orders_enabled": False,
        "telegram_enabled": False,
        "virtual_trade_opening_enabled": False,
    }
    created_at = str(history.get("created_at") or "")
    for candidate in candidates:
        plan = candidate.get("trade_plan") or {}
        technical = candidate.get("technical_confirmation") or {}
        if plan.get("available") is not True:
            candidate["agent_review"] = {
                "status": "blocked_before_ai",
                "reasons": ["Нет свежей двусторонней котировки или корректного ATR-плана"],
            }
            summary["blocked_before_ai"] += 1
            continue
        if technical.get("liquidity_confirmed") is not True:
            metrics = technical.get("liquidity_metrics") or {}
            candidate["agent_review"] = {
                "status": "blocked_before_ai",
                "reasons": [str(metrics.get("reason") or "Ликвидность не подтверждена измерениями Finam")],
            }
            summary["blocked_before_ai"] += 1
            continue
        if reviewer is None:
            candidate["agent_review"] = {
                "status": "skipped_no_ai_provider",
                "reasons": ["Не настроен ни один AI-провайдер"],
            }
            continue
        if summary["reviewed"] >= limit:
            candidate["agent_review"] = {
                "status": "deferred_review_budget",
                "reasons": ["Достигнут лимит AI-проверок на один запуск"],
            }
            summary["deferred"] += 1
            continue

        decision = review_candidate(_build_review_input(candidate, created_at), reviewer)
        candidate["agent_review"] = decision.to_dict()
        summary["reviewed"] += 1
        if decision.status == "approved":
            candidate["status"] = "ai_approved_shadow_candidate"
            summary["approved"] += 1
        else:
            candidate["status"] = "ai_rejected"
            summary["rejected"] += 1

    summary["token_usage"] = _usage(reviewer)
    return summary
