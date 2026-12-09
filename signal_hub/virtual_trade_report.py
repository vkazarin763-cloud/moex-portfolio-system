from __future__ import annotations

import json
import os
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

DB_PATH = os.getenv("SIGNAL_DB_PATH", "data/signals.sqlite3")
MOSCOW = ZoneInfo("Europe/Moscow")
TELEGRAM_API = "https://api.telegram.org"
MAX_REPORT_QUOTE_AGE_SECONDS = 900


def previous_business_report_time(now: datetime) -> datetime:
    """Previous weekday's 05:40 Moscow report boundary (Friday for Monday)."""
    local = now.astimezone(MOSCOW)
    day = local.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime.combine(day, time(5, 40), tzinfo=MOSCOW)


def _pct(value: float | None) -> str:
    return "н/д" if value is None else f"{value:+.3f}%"


def _moscow_stamp(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(MOSCOW).strftime("%d.%m %H:%M МСК")


def _quote_age(latest_at: str | None, now: datetime) -> tuple[str, bool]:
    if not latest_at:
        return "время неизвестно", False
    try:
        parsed = datetime.fromisoformat(latest_at.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        age_seconds = (now - parsed.astimezone(timezone.utc)).total_seconds()
    except (TypeError, ValueError):
        return "время не распознано", False
    if age_seconds < 0:
        return "временная метка из будущего", False
    if age_seconds < 3600:
        age = f"{int(age_seconds // 60)} мин."
    elif age_seconds < 86400:
        age = f"{age_seconds / 3600:.1f} ч"
    else:
        age = f"{age_seconds / 86400:.1f} дн."
    return age, age_seconds <= MAX_REPORT_QUOTE_AGE_SECONDS


def _direction_stats(rows: list[sqlite3.Row], direction: str) -> str:
    selected = [r for r in rows if r["direction"] == direction]
    if not selected:
        return f"{direction}: 0 закрытий"
    wins = sum(float(r["gross_return_pct"] or 0) > 0 for r in selected)
    losses = sum(float(r["gross_return_pct"] or 0) < 0 for r in selected)
    win_rate = wins / len(selected) * 100
    total = sum(float(r["gross_return_pct"] or 0) for r in selected)
    return f"{direction}: {len(selected)} закр. · win rate {win_rate:.1f}% · сумма {_pct(total)} · +{wins}/-{losses}"


def build_report(db_path: str = DB_PATH, now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    cutoff = previous_business_report_time(current).astimezone(timezone.utc).isoformat()

    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    try:
        trade_columns = {
            row[1] for row in db.execute("PRAGMA table_info(virtual_trades)").fetchall()
        }
        tables = {
            row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        tp1_expr = "t.tp1_hit" if "tp1_hit" in trade_columns else "0 AS tp1_hit"
        remaining_expr = (
            "t.remaining_fraction" if "remaining_fraction" in trade_columns
            else "1.0 AS remaining_fraction"
        )
        if "signals" in tables:
            signal_columns = {
                row[1] for row in db.execute("PRAGMA table_info(signals)").fetchall()
            }
            provider_targets_expr = (
                "s.target_prices" if "target_prices" in signal_columns
                else "'[]' AS target_prices"
            )
            system_targets_expr = (
                "s.system_target_prices" if "system_target_prices" in signal_columns
                else "'[]' AS system_target_prices"
            )
            signal_join = "LEFT JOIN signals s ON s.signal_id=t.signal_id"
        else:
            provider_targets_expr = "'[]' AS target_prices"
            system_targets_expr = "'[]' AS system_target_prices"
            signal_join = ""
        open_rows = db.execute(f"""
            SELECT t.instrument,t.direction,t.opened_at,t.entry_price,t.latest_at,
                   t.latest_price,t.gross_return_pct,{tp1_expr},{remaining_expr},
                   {provider_targets_expr},{system_targets_expr}
            FROM virtual_trades t {signal_join}
            WHERE t.status='open'
            ORDER BY t.opened_at DESC,t.instrument,t.direction
        """).fetchall()
        closed_rows = db.execute("""
            SELECT direction,gross_return_pct,exit_at,exit_reason,instrument
            FROM virtual_trades WHERE status='closed'
        """).fetchall()
        recent_closed = db.execute("""
            SELECT COUNT(*), SUM(gross_return_pct)
            FROM virtual_trades WHERE status='closed' AND exit_at>=?
        """, (cutoff,)).fetchone()
        recent_opened = db.execute("""
            SELECT COUNT(*) FROM virtual_trades
            WHERE opened_at>=? AND status IN ('open','closed')
        """, (cutoff,)).fetchone()[0]

        take_profit_audit = []
        if "source_take_profit_audit" in tables:
            take_profit_audit = db.execute("""
                SELECT source,observed_at,candidates,actionable,with_targets,
                       without_target_marker,marker_unparsed,
                       rejected_missing_instrument,rejected_invalid_direction
                FROM source_take_profit_audit
                ORDER BY marker_unparsed DESC, without_target_marker DESC,
                         candidates DESC, source
                LIMIT 8
            """).fetchall()

        fresh_open_rows = [r for r in open_rows if _quote_age(r["latest_at"], current)[1]]
        stale_open_count = len(open_rows) - len(fresh_open_rows)
        open_return = sum(float(r["gross_return_pct"] or 0) for r in fresh_open_rows)
        closed_return = sum(float(r["gross_return_pct"] or 0) for r in closed_rows)
        closed_count = len(closed_rows)
        wins = sum(float(r["gross_return_pct"] or 0) > 0 for r in closed_rows)
        losses = sum(float(r["gross_return_pct"] or 0) < 0 for r in closed_rows)
        win_rate = f"{wins / closed_count * 100:.1f}%" if closed_count else "пока нет закрытий"

        lines = [
            "📊 ВИРТУАЛЬНЫЕ СДЕЛКИ · ЕЖЕДНЕВНЫЙ ОТЧЁТ",
            f"На {current.astimezone(MOSCOW):%d.%m.%Y %H:%M} МСК",
            "",
            f"Открыто сейчас: {len(open_rows)}",
            f"Открытые с актуальной оценкой (котировка не старше 15 мин.): {len(fresh_open_rows)}",
            f"Открытые с устаревшей/неизвестной котировкой: {stale_open_count}",
            f"Сумма доходностей открытых по актуальным котировкам: {_pct(open_return) if fresh_open_rows else 'н/д'}",
            f"Закрыто всего: {closed_count} · прибыльных {wins} · убыточных {losses}",
            f"Win rate закрытых: {win_rate}",
            f"Сумма доходностей закрытых: {_pct(closed_return)}",
            _direction_stats(closed_rows, "LONG"),
            _direction_stats(closed_rows, "SHORT"),
            "",
            f"С прошлого буднего отчёта: открыто новых {recent_opened}, закрыто {recent_closed[0] or 0}",
            f"Сумма доходностей закрытых за период: {_pct(recent_closed[1])}",
        ]
        if "agent_token_usage" in tables:
            day_start = datetime.combine(
                current.astimezone(MOSCOW).date(), time.min, tzinfo=MOSCOW
            ).astimezone(timezone.utc).isoformat()
            usage_rows = db.execute("""
                SELECT provider, SUM(requests) AS requests,
                       SUM(usage_missing_requests) AS usage_missing_requests,
                       SUM(prompt_tokens) AS prompt_tokens,
                       SUM(completion_tokens) AS completion_tokens,
                       SUM(total_tokens) AS total_tokens
                FROM agent_token_usage
                WHERE recorded_at >= ?
                GROUP BY provider
            """, (day_start,)).fetchall()
            usage = {
                row["provider"]: row for row in usage_rows
            }
            lines.extend(["", "РАСХОД AI-ТОКЕНОВ С НАЧАЛА СУТОК (МСК)"])
            for provider, label in (("groq", "Groq"), ("gigachat", "GigaChat")):
                row = usage.get(provider)
                requests = int(row["requests"] or 0) if row else 0
                prompt = int(row["prompt_tokens"] or 0) if row else 0
                completion = int(row["completion_tokens"] or 0) if row else 0
                total = int(row["total_tokens"] or 0) if row else 0
                missing = int(row["usage_missing_requests"] or 0) if row else 0
                lines.append(
                    f"{label}: {requests} запросов · вход {prompt} · "
                    f"выход {completion} · всего {total} токенов"
                    + (f" · без статистики API: {missing}" if missing else "")
                )
            lines.append("Итого токенов: " + str(sum(
                int(row["total_tokens"] or 0) for row in usage_rows
            )) + " · источник: статистика API")
        if take_profit_audit:
            lines.extend(["", "АУДИТ ТЕЙКОВ ПО ПОСТАВЩИКАМ"])
            for row in take_profit_audit:
                lines.append(
                    f"{row['source']} · сбор {_moscow_stamp(row['observed_at'])}: "
                    f"публикаций {row['candidates']} · "
                    f"тейк распознан {row['with_targets']} · "
                    f"маркер есть, цена не распознана {row['marker_unparsed']} · "
                    f"маркера нет в тексте {row['without_target_marker']}"
                )
            lines.append(
                "Важно: проверяется только текст, полученный со страницы; "
                "изображения и скрытый/не загруженный текст не проверяются."
            )
        lines.extend(["", "ОТКРЫТЫЕ ПОЗИЦИИ"])
        if open_rows:
            for row in open_rows[:35]:
                progress = (
                    f"TP1 зафиксирован · остаток {float(row['remaining_fraction']) * 100:.0f}%"
                    if row["tp1_hit"] else "TP1 ещё не достигнут"
                )
                try:
                    provider_targets = json.loads(row["target_prices"] or "[]")
                except (TypeError, ValueError):
                    provider_targets = []
                try:
                    system_targets = json.loads(row["system_target_prices"] or "[]")
                except (TypeError, ValueError):
                    system_targets = []
                if provider_targets:
                    target_text = (
                        " · цели поставщика " +
                        "/".join(str(value) for value in provider_targets)
                    )
                elif system_targets:
                    target_text = (
                        " · цели системы H1 ATR " +
                        "/".join(str(value) for value in system_targets)
                    )
                else:
                    target_text = ""
                age, is_fresh = _quote_age(row["latest_at"], current)
                return_text = _pct(row["gross_return_pct"]) if is_fresh else "доходность сейчас н/д (котировка устарела)"
                quote_stamp = _moscow_stamp(row["latest_at"]) if row["latest_at"] else "время неизвестно"
                lines.append(
                    f"{row['instrument']} {row['direction']} · вход {row['entry_price']} · "
                    f"последняя цена {row['latest_price']} · {return_text} · "
                    f"{progress}{target_text} · котировка {quote_stamp} · возраст {age}"
                )
            if len(open_rows) > 35:
                lines.append(f"…ещё {len(open_rows) - 35} позиций не показано")
        else:
            lines.append("Нет открытых виртуальных позиций")

        lines.extend(["", "ЗАКРЫТИЯ С ПРОШЛОГО БУДНЕГО ОТЧЁТА"])
        recent_details = db.execute("""
            SELECT instrument,direction,gross_return_pct,exit_reason,exit_at
            FROM virtual_trades
            WHERE status='closed' AND exit_at>=?
            ORDER BY exit_at DESC LIMIT 15
        """, (cutoff,)).fetchall()
        if recent_details:
            for row in recent_details:
                reason = (row["exit_reason"] or "причина не указана").replace("_", " ")
                lines.append(
                    f"{row['instrument']} {row['direction']} · {_pct(row['gross_return_pct'])} · "
                    f"{reason} · {_moscow_stamp(row['exit_at'])}"
                )
        else:
            lines.append("Новых закрытий нет")

        lines.extend([
            "",
            "Доходность валовая: без комиссий и проскальзывания. "
            "Суммы процентов — арифметическая сумма доходностей отдельных сделок, "
            "не доходность единого портфеля. Открытые позиции оценены по последней "
            "сохранённой котировке. Доходность открытой позиции считается текущей только при возрасте котировки не более 15 минут; устаревшие оценки исключены из суммы доходностей открытых позиций.",
        ])
        return "\n".join(lines)[:3900]
    finally:
        db.close()


def send_report(message: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured")
    payload = json.dumps({
        "chat_id": chat_id, "text": message, "disable_web_page_preview": True
    }, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{TELEGRAM_API}/bot{token}/sendMessage", data=payload,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"Telegram API HTTP {exc.code}: {detail}") from exc
    if not result.get("ok"):
        raise RuntimeError("Telegram API rejected virtual-trade report")


if __name__ == "__main__":
    report = build_report()
    send_report(report)
    print(report)
