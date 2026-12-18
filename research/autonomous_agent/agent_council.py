"""Bounded advisory LLM council. Deterministic Python remains authoritative."""
import argparse
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GIGA_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
GIGA_URL = "https://api.giga.chat/v1/chat/completions"
MAX_CALLS = 5
MAX_TOKENS = 1400
MAX_RETRIES = 3
TIMEOUT = (15, 75)


def read_json(path):
    with open(path, encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def evidence_summary(si, mix, sberf):
    # Keep provider prompts small: send decision-useful aggregates, never full
    # walk-forward timelines/matrices or raw daily data.
    cross = {}
    for name, report in (("MIX", mix), ("SBRF", sberf)):
        rows = [r for r in report.get("results", [])
                if r.get("ticks_per_side") == 2.0 and r.get("expiry_buffer_calendar_days") == 7]
        fields = ("strategy", "net_pnl_rub_per_contract", "max_drawdown_rub_per_contract",
                  "annualized_daily_sharpe", "trade_count",
                  "largest_gross_trade_pct_of_total_gross_profit",
                  "net_pnl_after_removing_largest_gross_trade_approx_rub")
        cross[name] = {"instrument": report.get("instrument"), "period": report.get("period"),
                       "bars": report.get("bars"),
                       "rows": [{k: r.get(k) for k in fields} for r in rows],
                       "limitations": report.get("limitations", [])[:5]}
    si_fields = ("hypothesis_id", "net_pnl_rub_per_contract", "max_drawdown_rub_per_contract",
                 "annualized_daily_sharpe", "active_days",
                 "execution_count_including_rolls_and_final_exit", "decision",
                 "reference_account_50000_rub")
    ranking = [{k: r.get(k) for k in si_fields}
               for r in si.get("ranking_at_highest_cost", [])[:8]]
    wf = si.get("walk_forward_regime_evaluation", {})
    wf_rows = wf.get("strategies", []) if isinstance(wf, dict) else []
    # Some report versions store aggregate comparisons under different keys.
    wf_summary = {"method": wf.get("method"), "fold_count": wf.get("fold_count"),
                  "comparisons": wf_rows[:8]} if isinstance(wf, dict) else {}
    return {
        "capital_reference_rub": 50000,
        "Si": {"period": si.get("period"), "bars": si.get("bars"),
              "oos_ranking_highest_cost": ranking,
              "walk_forward_summary": wf_summary,
              "interpretation_limits": si.get("interpretation_limits", [])[:6]},
        "cross_instrument": cross,
        "rules": ["Use supplied deterministic metrics; never invent or recalculate missing figures.",
                  "Per-contract P/L divided by 50,000 RUB is illustrative, not an account backtest.",
                  "MIX/SBRF candidates were selected on Si, so replication is not untouched independent discovery.",
                  "Exchange fees, actual spread, market impact and historical margin are not fully modeled.",
                  "SBRF deliverable settlement is not modeled."]
    }

def _resolve_evidence_path(root, path):
    value = root
    for part in str(path).split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            raise KeyError(path)
    return value


def validate_structured_output(raw, context):
    """Validate every model-declared factual claim against an exact evidence path."""
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {"format_status": "invalid_json", "validated_facts": [],
                "unsupported_facts": [{"claim": "Ответ не является JSON", "reason": "invalid_json"}],
                "hypotheses": [], "unknowns": [], "recommendations": []}
    if not isinstance(parsed, dict):
        parsed = {}
    validated, unsupported = [], []
    for fact in parsed.get("facts", []) if isinstance(parsed.get("facts", []), list) else []:
        if not isinstance(fact, dict) or not fact.get("evidence_path"):
            unsupported.append({"claim": fact.get("claim") if isinstance(fact, dict) else str(fact),
                                "reason": "missing_evidence_path"})
            continue
        try:
            expected = _resolve_evidence_path(context, fact["evidence_path"])
        except (KeyError, TypeError, ValueError):
            unsupported.append({"claim": fact.get("claim"), "evidence_path": fact.get("evidence_path"),
                                "reason": "evidence_path_not_found"})
            continue
        supplied = fact.get("value")
        matches = supplied == expected
        if isinstance(supplied, (int, float)) and isinstance(expected, (int, float)):
            matches = abs(float(supplied) - float(expected)) <= max(1e-8, abs(float(expected))*1e-8)
        if matches:
            validated.append({"claim": fact.get("claim"), "evidence_path": fact["evidence_path"],
                              "value": expected})
        else:
            unsupported.append({"claim": fact.get("claim"), "evidence_path": fact["evidence_path"],
                                "supplied_value": supplied, "evidence_value": expected,
                                "reason": "value_mismatch"})
    return {"format_status": "valid_json", "validated_facts": validated,
            "unsupported_facts": unsupported,
            "hypotheses": parsed.get("hypotheses", []) if isinstance(parsed.get("hypotheses", []), list) else [],
            "unknowns": parsed.get("unknowns", []) if isinstance(parsed.get("unknowns", []), list) else [],
            "recommendations": parsed.get("recommendations", []) if isinstance(parsed.get("recommendations", []), list) else []}


def post_json(url, headers, body):
    response = None
    for attempt in range(MAX_RETRIES):
        response = requests.post(url, headers=headers, json=body, timeout=TIMEOUT)
        if response.status_code == 429 or response.status_code in (500, 502, 503, 504):
            if attempt + 1 < MAX_RETRIES:
                retry_after = response.headers.get("Retry-After", "")
                try:
                    delay = min(30.0, max(0.0, float(retry_after)))
                except (TypeError, ValueError):
                    delay = min(8.0, 2.0 ** attempt)
                time.sleep(delay)
                continue
        if not response.ok:
            detail = (response.text or "")[:300].replace("\\n", " ")
            raise requests.HTTPError(
                f"HTTP {response.status_code} from provider: {detail}", response=response
            )
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Provider returned non-object JSON")
        return data
    raise requests.HTTPError("Provider request retries exhausted", response=response)


def groq_call(messages, api_key, model):
    data = post_json(GROQ_URL, {"Authorization": f"Bearer {api_key}",
                                "Content-Type": "application/json"},
                     {"model": model, "messages": messages, "temperature": 0.2,
                      "max_completion_tokens": MAX_TOKENS, "reasoning_effort": "low"})
    content = data["choices"][0]["message"].get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Groq returned an empty answer; retry with fallback provider")
    return content, data.get("usage", {})


def giga_call(messages, credentials, scope, model):
    auth = requests.post(GIGA_OAUTH_URL, headers={
        "Authorization": f"Basic {credentials}", "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json", "RqUID": str(uuid.uuid4())},
        data={"scope": scope}, timeout=TIMEOUT)
    auth.raise_for_status()
    token = auth.json().get("access_token")
    if not token:
        raise ValueError("GigaChat OAuth response has no access_token")
    data = post_json(GIGA_URL, {"Authorization": f"Bearer {token}",
                                "Content-Type": "application/json"},
                     {"model": model, "messages": messages, "stream": False,
                      "temperature": 0.2, "max_tokens": MAX_TOKENS})
    content = data["choices"][0]["message"].get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("GigaChat returned an empty answer")
    return content, data.get("usage", {})


def run_council(si_path, mix_path, sberf_path, output_path):
    evidence = evidence_summary(read_json(si_path), read_json(mix_path), read_json(sberf_path))
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    giga_credentials = os.getenv("GIGACHAT_CREDENTIALS", "").strip()
    groq_model = os.getenv("GROQ_MODEL", "").strip() or "openai/gpt-oss-20b"
    giga_model = os.getenv("GIGACHAT_MODEL", "").strip() or "GigaChat-2"
    giga_scope = os.getenv("GIGACHAT_SCOPE", "").strip() or "GIGACHAT_API_PERS"
    roles = [
        ("strategy_discovery", "Исследователь стратегий",
         "Предложи максимум 3 новые гипотезы MOEX, не повторяй SMA slope, price/SMA, MACD, trend и vol-scaled momentum. Для каждой: механизм, точные правила, данные, риск переобучения, критерий опровержения."),
        ("regime_research", "Аналитик режимов",
         "Какие выводы о рыночных режимах допустимы? Предложи до 3 заранее фиксируемых проверок режима без look-ahead и selection bias. Укажи недостающие данные."),
        ("quant_review", "Количественный исследователь",
         "Проведи аудит метрик и дизайна: сопоставимость периодов, концентрация сделок, знаменатель 50k, multiple testing, недостающие издержки. Предложи детерминированные тесты."),
        ("skeptical_review", "Независимый критик",
         "Попытайся опровергнуть привлекательные результаты. Выдели блокирующие проблемы: утечки, переобучение, зависимость от лучших сделок, комиссии, спред, маржа, переносы. Не выдумывай цифры."),
        ("research_director", "Руководитель исследования",
         "Сведи предыдущие отзывы и выбери 3 наиболее ценных следующих эксперимента с порядком и критериями принятия/отклонения. Не выбирай стратегию для реальной торговли.")
    ]
    completed, skipped, usage = [], [], {}
    for role, title, task in roles[:MAX_CALLS]:
        context = {"evidence": evidence}
        if role == "research_director":
            context["prior_agent_reviews"] = completed
        messages = [
            {"role": "system", "content": "Ты участник команды исследования систематической торговли. Отвечай ТОЛЬКО валидным JSON-объектом без Markdown. Схема: {facts:[{claim:string,evidence_path:string,value:any}],hypotheses:[string],unknowns:[string],recommendations:[string]}. Каждый факт обязан содержать evidence_path, указывающий на точное поле внутри объекта ДАННЫЕ (например evidence.cross_instrument.MIX.rows.0.annualized_daily_sharpe), и value, точно равное этому полю. Не вычисляй новые факты и не округляй числа. Если точного поля нет, перенеси утверждение в hypotheses или unknowns. Разделяй гипотезы и факты. Не давай торговых сигналов."},
            {"role": "user", "content": task + "\n\nДАННЫЕ:\n" + json.dumps(context, ensure_ascii=False)}
        ]
        providers = []
        if groq_key:
            providers.append(("groq", groq_model))
        if giga_credentials:
            providers.append(("gigachat", giga_model))
        if not providers:
            skipped.append({"role": role, "status": "no_provider_credentials"})
            continue
        failures = []
        for provider, model in providers:
            try:
                if provider == "groq":
                    answer, tokens = groq_call(messages, groq_key, groq_model)
                else:
                    answer, tokens = giga_call(messages, giga_credentials, giga_scope, giga_model)
                validation = validate_structured_output(answer, context)
                completed.append({"role": role, "title": title, "provider": provider,
                                  "fallback_used": provider != "groq", "model": model,
                                  "status": "completed", "content": answer,
                                  "structured_validation": validation, "usage": tokens})
                usage[role] = {"provider": provider, **tokens}
                break
            except Exception as exc:
                failures.append({"provider": provider, "error_type": type(exc).__name__,
                                 "message": str(exc)[:400]})
        else:
            skipped.append({"role": role, "status": "all_providers_failed", "attempts": failures})
    report = {
        "schema_version": 2, "status": "completed" if completed else "unavailable",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "advisory_only_no_trading_actions", "max_agent_roles": MAX_CALLS, "provider_order": ["groq", "gigachat"],
        "max_output_tokens_per_call": MAX_TOKENS,
        "providers": {"primary": "groq", "fallback": "gigachat", "groq": {"configured": bool(groq_key), "model": groq_model},
                      "gigachat": {"configured": bool(giga_credentials), "model": giga_model, "scope": giga_scope}},
        "completed_agents": completed, "usage_by_agent": usage, "errors_or_skips": skipped,
        "deterministic_evidence_digest": evidence,
        "guardrails": ["LLM output never changes numeric backtests or promotion gates.",
                       "LLM cannot modify strategy code, workflows, secrets or production systems.",
                       "No broker, order placement, Telegram, cron or live trading access."]
    }
    Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--si", default="autonomous-strategy-batch.json")
    parser.add_argument("--mix", default="mix-cross-instrument-validation.json")
    parser.add_argument("--sberf", default="sberf-cross-instrument-validation.json")
    parser.add_argument("--output", default="llm-research-council.json")
    args = parser.parse_args()
    report = run_council(args.si, args.mix, args.sberf, args.output)
    print(json.dumps({"status": report["status"], "completed_agents": len(report["completed_agents"]),
                      "errors_or_skips": len(report["errors_or_skips"]), "output": args.output}))


if __name__ == "__main__":
    main()
