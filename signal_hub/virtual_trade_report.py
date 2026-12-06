from __future__ import annotations

import os
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

DB_PATH = os.getenv("SIGNAL_DB_PATH", "data/signals.sqlite3")
MOSCOW = ZoneInfo("Europe/Moscow")
TELEGRAM_API = "https://api.telegram.org"


def previous_business_report_time(now: datetime) -> datetime:
    """Previous weekday's 05:40 Moscow report boundary (Friday for Monday)."""
    local = now.astimezone(MOSCOW)
    day = local.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime.combine(day, time(5, 40), tzinfo=MOSCOW)


def _pct(value: float | None) -> str:
    if value is None:
        return "н/д"
    return f"{value:+.3f}%"


def build_report(db_path: str = DB_PATH, now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    cutoff = previous_business_report_time(current).astimezone(timezone.utc).isoformat()

    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    try:
        open_rows = db.execute("""
            SELECT instrument,direction,opened_at,entry_price,latest_at,latest_price,
                   gross_return_pct
            FROM virtual_trades
            WHERE status='open'
            ORDER BY opened_at DESC,instrument,direction
        """).fetchall()
        closed_rows = db.execute("""
            SELECT direction,gross_return_pct,exit_at,exit_reason,instrument
            FROM virtual_trades
            WHERE status='closed'
        """).fetchall()
        recent_closed = db.execute("""
            SELECT COUNT(*),
                   SUM(CASE WHEN gross_return_pct>0 THEN 1 ELSE 0 END),
                   SUM(CASE WHEN gross_return_pct<0 THEN 1 ELSE 0 END),
                   SUM(gross_return_pct)
            FROM virtual_trades
            WHERE status='closed' AND exit_at>=?
        """, (cutoff,)).fetchone()
        recent_opened = db.execute("""
            SELECT COUNT(*) FROM virtual_trades
            WHERE opened_at>=? AND status IN ('open','closed')
        """, (cutoff,)).fetchone()[0]
        open_return = sum(float(r["gross_return_pct"] or 0) for r in open_rows)
        closed_return = sum(float(r["gross_return_pct"] or 0) for r in closed_rows)
        closed_count = len(closed_rows)
        wins = sum(float(r["gross_return_pct"] or 0) > 0 for r in closed_rows)
        losses = sum(float(r["gross_return_pct"] or 0) < 0 for r in closed_rows)

        lines = [
            "📊 ВИРТУАЛЬНЫЕ СДЕЛКИ · ЕЖЕДНЕВНЫЙ ОТЧЁТ",
            f"На {current.astimezone(MOSCOW):%d.%m.%Y %H:%M} МСК",
            "",
            f"Открыто сейчас: {len(open_rows)}",
            f"Плавающий результат открытых: {_pct(open_return)} суммарно",
            f"Закрыто всего: {closed_count} · прибыльных {wins} · убыточных {losses}",
            f"Win rate закрытых: {wins / closed_count * 100:.1f}%" if closed_count else "Win rate закрытых: пока нет закрытий",
            f"Суммарный результат закрытых: {_pct(closed_return)}",
            "",
            f"С прошлого отчёта: открыто новых {recent_opened}, закрыто {recent_closed[0] or 0}",
            f"Результат закрытых за период: {_pct(recent_closed[3])}",
            "",
            "ОТКРЫТЫЕ ПОЗИЦИИ",
        ]
        if open_rows:
            for row in open_rows[:35]:
                lines.append(
                    f"{row['instrument']} {row['direction']} · вход {row['entry_price']} · "
                    f"сейчас {row['latest_price']} · {_pct(row['gross_return_pct'])}"
                )
            if len(open_rows) > 35:
                lines.append(f"…ещё {len(open_rows) - 35} позиций не показано")
        else:
            lines.append("Нет открытых виртуальных позиций")

        lines.extend(["", "ЗАКРЫТИЯ С ПРОШЛОГО ОТЧЁТА"])
        recent_details = db.execute("""
            SELECT instrument,direction,gross_return_pct,exit_reason,exit_at
            FROM virtual_trades
            WHERE status='closed' AND exit_at>=?
            ORDER BY exit_at DESC
            LIMIT 15
        """, (cutoff,)).fetchall()
        if recent_details:
            for row in recent_details:
                reason = (row["exit_reason"] or "причина не указана").replace("_", " ")
                lines.append(
                    f"{row['instrument']} {row['direction']} · "
                    f"{_pct(row['gross_return_pct'])} · {reason}"
                )
        else:
            lines.append("Новых закрытий нет")

        lines.extend([
            "",
            "Доходность валовая: без комиссий и проскальзывания. "
            "Открытые позиции оценены по последней сохранённой котировке; "
            "время последней котировки указано в карточке каждой позиции.",
        ])
        return "\n".join(lines)[:3900]
    finally:
        db.close()


def send_report(message: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured")
    payload = (
        '{"chat_id":' + __import__("json").dumps(chat_id) +
        ',"text":' + __import__("json").dumps(message, ensure_ascii=False) +
        ',"disable_web_page_preview":true}'
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{TELEGRAM_API}/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            import json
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
