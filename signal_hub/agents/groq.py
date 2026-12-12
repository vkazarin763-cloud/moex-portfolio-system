from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from .core import AgentOpinion
from .json_output import parse_json_object


def _optional_token_count(value: Any) -> int | None:
    try:
        count = int(value)
    except (TypeError, ValueError):
        return None
    return count if count >= 0 else None


class GroqReviewer:
    """Single compact Groq review call per shortlisted signal; never sends orders."""

    def __init__(self, api_key: str | None = None, model: str | None = None,
                 timeout: int = 25) -> None:
        self.api_key = (api_key if api_key is not None else os.getenv("GROQ_API_KEY", "")).strip()
        self.model = model or os.getenv("GROQ_MODEL") or "qwen/qwen3.8-27b"
        self.timeout = timeout
        self.usage_events: list[dict[str, int | None]] = []
        if not self.api_key:
            raise RuntimeError("GROQ_API_KEY is not configured")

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
            "Важно различать таймфреймы: technical_confirmation.trend_confirmed — подтверждение направления D1 по EMA20/EMA50. "
            "Поле trade_plan.trend — локальный тренд H1 по EMA9/EMA21, используемый только для выбора адаптивного расширения целей. "
            "Значения D1 и H1 могут различаться без логического противоречия; не называй это конфликтом само по себе. "
            "Оцени каждое подтверждение в рамках его таймфрейма. Реальное противоречие есть только при несовместимых данных "
            "одного и того же таймфрейма или направления. "
            "Ответь только JSON: {verdict: approve|reject|uncertain, confidence: integer 0..100, "
            "reasons: string[], blockers: string[]}. Approve означает, что исходная публикация "
            "действительно содержит осмысленную торговую идею именно по указанному инструменту и направлению."
        )
        payload = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 320,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(prompt_data, ensure_ascii=False)},
            ],
        }
        request = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json",
                     # urllib otherwise sends Python-urllib/<version>, which
                     # Groq Cloudflare can reject with browser-signature 1010.
                     "User-Agent": "moex-portfolio-system/1.0 (+https://github.com/vkazarin763-cloud/moex-portfolio-system)"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw_body = exc.read().decode("utf-8", errors="replace").strip()
            try:
                error_body = json.loads(raw_body)
                error_message = (
                    error_body.get("error", {}).get("message")
                    or error_body.get("message")
                    or raw_body
                    or exc.reason
                )
            except (json.JSONDecodeError, AttributeError):
                error_message = raw_body or str(exc.reason)
            # Keep diagnostics useful while never logging request headers or credentials.
            headers = exc.headers or {}
            request_id = headers.get("x-groq-request-id") or headers.get("x-request-id")
            cf_ray = headers.get("cf-ray")
            server = headers.get("server")
            content_type = headers.get("content-type")
            details = [f"Groq API HTTP {exc.code}: {str(error_message)[:420]}"]
            if request_id:
                details.append(f"request_id={str(request_id)[:100]}")
            if cf_ray:
                details.append(f"cf_ray={str(cf_ray)[:100]}")
            if server:
                details.append(f"server={str(server)[:80]}")
            if content_type:
                details.append(f"content_type={str(content_type)[:100]}")
            raise RuntimeError("; ".join(details)) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(
                f"Groq API connection error: {type(exc).__name__}"
            ) from exc
        usage = result.get("usage") if isinstance(result, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        self.usage_events.append({
            "prompt_tokens": _optional_token_count(usage.get("prompt_tokens")),
            "completion_tokens": _optional_token_count(usage.get("completion_tokens")),
            "total_tokens": _optional_token_count(usage.get("total_tokens")),
        })
        try:
            choice = result["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("Groq API response has no message content") from exc
        if choice.get("finish_reason") == "length":
            raise RuntimeError(
                "Groq response was truncated at max_tokens; increase output budget or shorten the review input"
            )
        data = parse_json_object(content, "Groq")
        verdict = str(data.get("verdict") or "uncertain").lower()
        if verdict not in {"approve", "reject", "uncertain"}:
            verdict = "uncertain"
        try:
            confidence = max(0, min(100, int(data.get("confidence", 0))))
        except (TypeError, ValueError):
            confidence = 0
        reasons = tuple(str(x)[:300] for x in data.get("reasons", [])[:5])
        blockers = tuple(str(x)[:300] for x in data.get("blockers", [])[:5])
        return AgentOpinion("ai_reviewer_groq", verdict, confidence, reasons, blockers)
