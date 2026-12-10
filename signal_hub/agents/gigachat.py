from __future__ import annotations

import json
import os
import uuid
from typing import Any

import requests

from .core import AgentOpinion
from .json_output import parse_json_object


def _optional_token_count(value: Any) -> int | None:
    try:
        count = int(value)
    except (TypeError, ValueError):
        return None
    return count if count >= 0 else None


class GigaChatReviewer:
    """Sequential GigaChat reviewer with one cached OAuth token per workflow run."""

    TOKEN_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
    CHAT_URL = "https://api.giga.chat/v1/chat/completions"

    def __init__(self, credentials: str | None = None, scope: str | None = None,
                 model: str | None = None, timeout: int = 20) -> None:
        self.credentials = (credentials if credentials is not None
                            else os.getenv("GIGACHAT_CREDENTIALS", "")).strip()
        self.scope = scope or os.getenv("GIGACHAT_SCOPE") or "GIGACHAT_API_PERS"
        # Current API model identifier for the low-cost GigaChat 2 Lite model.
        self.model = model or os.getenv("GIGACHAT_MODEL") or "GigaChat-2"
        self.timeout = timeout
        self._access_token: str | None = None
        self.usage_events: list[dict[str, int | None]] = []
        if not self.credentials:
            raise RuntimeError("GIGACHAT_CREDENTIALS is not configured")

    def _token(self) -> str:
        if self._access_token:
            return self._access_token
        response = requests.post(
            self.TOKEN_URL,
            headers={
                "Authorization": f"Basic {self.credentials}",
                "RqUID": str(uuid.uuid4()),
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={"scope": self.scope},
            timeout=self.timeout,
        )
        if not response.ok:
            raise RuntimeError(f"GigaChat OAuth HTTP {response.status_code}: {response.text[:240]}")
        token = response.json().get("access_token")
        if not token:
            raise RuntimeError("GigaChat OAuth response has no access_token")
        self._access_token = str(token)
        return self._access_token

    def review(self, candidate: dict[str, Any]) -> AgentOpinion:
        prompt_data = {
            "source": candidate.get("source"),
            "source_url": candidate.get("source_url"),
            "published_at": candidate.get("published_at"),
            "instrument": candidate.get("instrument"),
            "direction": candidate.get("direction"),
            "horizon": candidate.get("horizon"),
            "entry_text": candidate.get("entry_text"),
            "source_entry_price": candidate.get("entry_price"),
            "source_stop_price": candidate.get("stop_price"),
            "source_target_prices": candidate.get("target_prices") or [],
            "raw_text": str(candidate.get("raw_text") or "")[:3500],
            "trade_plan": candidate.get("trade_plan") or {"available": False},
            "technical_confirmation": candidate.get("technical_confirmation") or {},
            "independent_sources": candidate.get("independent_sources", 1),
            "idea_origin": candidate.get("idea_origin"),
            "filter_score": (candidate.get("filter_result") or {}).get("score"),
        }
        system = (
            "Ты независимый аналитик сигналов Московской биржи. Проверь только предоставленные факты. "
            + ("Это независимый технический сетап, сформированный системой по котировкам Finam и закрытым свечам, "
               "а не внешняя публикация. Оцени обоснованность направления и согласованность технических данных; "
               "не требуй внешнего автора или публикацию. "
               if candidate.get("idea_origin") == "independent_agent_analysis" else "")
            + "Не придумывай котировки, цены, уровни входа, стопа или тейков, события и источники. "
            + "Ценовые уровни разрешено упоминать только если они дословно подтверждены raw_text/source_* "
            "или присутствуют в trade_plan. Если trade_plan.available=false, это означает, что система "
            "не смогла построить безопасный план: не предлагай и не угадывай уровни. "
            "Не рассчитывай и не меняй торговый план; уровни рассчитываются отдельным детерминированным "
            "модулем по Finam и закрытым H1-свечам. Оцени только достоверность исходной идеи и согласованность "
            "фактов. Если данных мало или есть противоречие, выбери uncertain или reject. "
            "Не меняй инструмент и направление. LONG и SHORT равноправны. "
            "Ответь только JSON: {verdict: approve|reject|uncertain, confidence: integer 0..100, "
            "reasons: string[], blockers: string[]}. Approve означает, что исходная публикация "
            "действительно содержит осмысленную торговую идею именно по указанному инструменту и направлению."
        )
        response = requests.post(
            self.CHAT_URL,
            headers={"Authorization": f"Bearer {self._token()}",
                     "Content-Type": "application/json"},
            json={
                "model": self.model,
                "temperature": 0,
                "max_tokens": 260,
                "response_format": {
                    "type": "json_schema",
                    "schema": {
                        "type": "object",
                        "properties": {
                            "verdict": {
                                "type": "string",
                                "enum": ["approve", "reject", "uncertain"],
                            },
                            "confidence": {
                                "type": "integer",
                                "minimum": 0,
                                "maximum": 100,
                            },
                            "reasons": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "blockers": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["verdict", "confidence", "reasons", "blockers"],
                        "additionalProperties": False,
                    },
                    "strict": True,
                },
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(prompt_data, ensure_ascii=False)},
                ],
            },
            timeout=self.timeout,
        )
        if not response.ok:
            raise RuntimeError(f"GigaChat API HTTP {response.status_code}: {response.text[:300]}")
        try:
            response_data = response.json()
            usage = response_data.get("usage") if isinstance(response_data, dict) else None
            usage = usage if isinstance(usage, dict) else {}
            self.usage_events.append({
                "prompt_tokens": _optional_token_count(usage.get("prompt_tokens")),
                "completion_tokens": _optional_token_count(usage.get("completion_tokens")),
                "total_tokens": _optional_token_count(usage.get("total_tokens")),
            })
            content = response_data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            body_excerpt = " ".join(response.text.split())[:220]
            raise RuntimeError(
                f"GigaChat API returned an invalid response envelope: {body_excerpt}"
            ) from exc
        data = parse_json_object(content, "GigaChat")
        verdict = str(data.get("verdict") or "uncertain").lower()
        if verdict not in {"approve", "reject", "uncertain"}:
            verdict = "uncertain"
        try:
            confidence = max(0, min(100, int(data.get("confidence", 0))))
        except (TypeError, ValueError):
            confidence = 0
        reasons = tuple(str(x)[:300] for x in data.get("reasons", [])[:5])
        blockers = tuple(str(x)[:300] for x in data.get("blockers", [])[:5])
        return AgentOpinion("ai_reviewer_gigachat", verdict, confidence, reasons, blockers)
