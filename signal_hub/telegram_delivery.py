from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def _format_signal(review: dict[str, Any], run_url: str) -> str:
    plan = review.get("trade_plan") or {}
    targets = plan.get("targets") or []
    instrument = str(review.get("instrument") or "не указан")
    direction = str(review.get("direction") or "не указан")
    entry = plan.get("entry", "не рассчитан")
    stop = plan.get("stop", "не рассчитан")
    lines = [
        "СИГНАЛ ИИ-АГЕНТОВ MOEX",
        "",
        f"Инструмент: {instrument}",
        f"Направление: {direction}",
        f"Вход (Finam): {entry}",
        f"Стоп (Finam): {stop}",
        f"TP1: {targets[0] if len(targets) > 0 else '—'}",
        f"TP2: {targets[1] if len(targets) > 1 else '—'}",
        f"TP3: {targets[2] if len(targets) > 2 else '—'}",
        f"Качество сетапа (quality-v1): {review.get('quality_score', '—')}/100",
        f"Консенсус агентов: {review.get('consensus', '—')}",
        f"Уверенность AI: {review.get('ai_confidence', '—')}/100",
        "Состав оценки: " + ", ".join(
            f"{key} {value:g}" for key, value in (review.get("quality_score_components") or {}).items()
        ),
        "",
        f"Проверка и отчёт: {run_url}",
        "",
        "Только аналитический сигнал. Реальные заявки не отправляются.",
    ]
    return "\n".join(lines)[:3900]


def deliver(report_path: Path) -> dict[str, Any]:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_value = os.getenv("TELEGRAM_CHAT_IDS", "").strip() or os.getenv("TELEGRAM_CHAT_ID", "").strip()
    chat_ids = [item.strip() for item in chat_value.split(",") if item.strip()]
    run_url = (
        f"{os.getenv('GITHUB_SERVER_URL', 'https://github.com')}/"
        f"{os.getenv('GITHUB_REPOSITORY', 'vkazarin763-cloud/moex-portfolio-system')}/"
        f"actions/runs/{os.getenv('GITHUB_RUN_ID', 'local')}"
    )
    outcomes: list[dict[str, Any]] = []

    approved = [item for item in report.get("agent_reviews", []) if item.get("status") == "approved"]
    if not token or not chat_ids:
        outcomes = [
            {"instrument": item.get("instrument"), "direction": item.get("direction"),
             "status": "failed", "reason": "telegram_secrets_not_configured"}
            for item in approved
        ]
    else:
        for review in approved:
            text = _format_signal(review, run_url)
            delivered_to: list[str] = []
            errors: list[str] = []
            for chat_id in chat_ids:
                request = urllib.request.Request(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    data=json.dumps({
                        "chat_id": chat_id,
                        "text": text,
                        "disable_web_page_preview": True,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(request, timeout=20) as response:
                        result = json.loads(response.read().decode("utf-8"))
                    if result.get("ok"):
                        delivered_to.append(chat_id)
                    else:
                        errors.append("telegram_api_rejected")
                except urllib.error.HTTPError as exc:
                    errors.append(f"telegram_http_{exc.code}")
                except Exception as exc:
                    errors.append(type(exc).__name__)
            outcomes.append({
                "instrument": review.get("instrument"),
                "direction": review.get("direction"),
                "status": "sent" if delivered_to and not errors else ("partial" if delivered_to else "failed"),
                "delivered_to_count": len(delivered_to),
                "errors": errors,
            })

    report["telegram_delivery"] = outcomes
    report["telegram_sent"] = sum(item["status"] in {"sent", "partial"} for item in outcomes)
    report["telegram_failed"] = sum(item["status"] == "failed" for item in outcomes)
    report["telegram_duplicates"] = 0
    report["delivery_method"] = "direct_telegram_bot_api"
    report["delivery_enabled"] = bool(token and chat_ids)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "delivery_method": report["delivery_method"],
        "approved": len(approved),
        "sent": report["telegram_sent"],
        "failed": report["telegram_failed"],
        "outcomes": outcomes,
    }, ensure_ascii=False))
    if approved and (not token or not chat_ids):
        raise SystemExit("Approved signals exist, but Telegram secrets are not configured.")
    if any(item["status"] != "sent" for item in outcomes):
        raise SystemExit("One or more Telegram deliveries failed or were partial.")


if __name__ == "__main__":
    deliver(Path(os.getenv("MARKET_SCAN_OUTPUT", "market-scan-shadow.json")))
