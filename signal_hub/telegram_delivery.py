from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def _copy_ticker(instrument: str) -> str | None:
    """Return the bare Finam ticker for Telegram's native copy-text button."""
    ticker, separator, mic = str(instrument or "").strip().partition("@")
    if not separator or not ticker or not mic or len(ticker) > 256:
        return None
    return ticker.upper()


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
    ]
    return "\n".join(lines)[:3900]


def _send_telegram_message(request: urllib.request.Request, *, attempts: int = 3) -> tuple[bool, int, str | None]:
    """Retry only transient transport, rate-limit, and server failures."""
    last_error: str | None = None
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                result = json.loads(response.read().decode("utf-8"))
            if result.get("ok"):
                return True, attempt, None
            return False, attempt, "telegram_api_rejected"
        except urllib.error.HTTPError as exc:
            last_error = f"telegram_http_{exc.code}"
            retryable = exc.code == 429 or 500 <= exc.code <= 599
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                delay = min(max(float(retry_after), 0.0), 8.0) if retry_after else min(2 ** (attempt - 1), 4)
            except (TypeError, ValueError):
                delay = min(2 ** (attempt - 1), 4)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = type(exc).__name__
            retryable = True
            delay = min(2 ** (attempt - 1), 4)
        except Exception as exc:
            return False, attempt, type(exc).__name__
        if not retryable or attempt >= attempts:
            return False, attempt, last_error
        time.sleep(delay)
    return False, attempts, last_error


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
            attempts_total = 0
            for chat_id in chat_ids:
                request = urllib.request.Request(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    data=json.dumps({
                        "chat_id": chat_id,
                        "text": text,
                        "disable_web_page_preview": True,
                        **({
                            "reply_markup": {
                                "inline_keyboard": [[{
                                    "text": f"📋 {_copy_ticker(str(review.get('instrument') or ''))}",
                                    "copy_text": {"text": _copy_ticker(str(review.get("instrument") or ""))},
                                }]]
                            }
                        } if _copy_ticker(str(review.get("instrument") or "")) else {}),
                    }, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                sent, attempts_used, error = _send_telegram_message(request)
                attempts_total += attempts_used
                if sent:
                    delivered_to.append(chat_id)
                else:
                    errors.append(error or "telegram_delivery_failed")
            outcomes.append({
                "instrument": review.get("instrument"),
                "direction": review.get("direction"),
                "status": "sent" if delivered_to and not errors else ("partial" if delivered_to else "failed"),
                "delivered_to_count": len(delivered_to),
                "attempts_total": attempts_total,
                "errors": errors,
            })

    report["telegram_delivery"] = outcomes
    report["telegram_sent"] = sum(item["status"] in {"sent", "partial"} for item in outcomes)
    report["telegram_failed"] = sum(item["status"] == "failed" for item in outcomes)
    report["telegram_duplicates"] = 0
    report["agent_gateway_delivery_enabled"] = bool(report.get("delivery_enabled"))
    report["delivery_method"] = "direct_telegram_bot_api"
    report["telegram_gateway"] = "Telegram Bot API" if token and chat_ids else "not_configured"
    report["delivery_enabled"] = bool(token and chat_ids)
    report["delivery_report_updated"] = True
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
