from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from .finam_marketdata import FinamMarketData
from .signal_filter import evaluate_signal

DB_PATH = os.getenv("SIGNAL_DB_PATH", "data/signals.sqlite3")
TELEGRAM_API = "https://api.telegram.org"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH, timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("""
        CREATE TABLE IF NOT EXISTS telegram_notification_state (
            signal_id TEXT PRIMARY KEY,
            decision TEXT NOT NULL,
            score INTEGER NOT NULL,
            status TEXT NOT NULL,
            message TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            sent_at TEXT,
            last_error TEXT
        )
    """)
    db.commit()
    return db


def _send(message: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured")
    payload = json.dumps({
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": True,
    }).encode("utf-8")
    request = urllib.request.Request(
        f"{TELEGRAM_API}/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Telegram API HTTP {exc.code}: {detail}") from exc
    if not result.get("ok"):
        raise RuntimeError("Telegram API rejected the message")


def _message(signal: sqlite3.Row, score: int, decision: str) -> str:
    label = "СИЛЬНЫЙ СИГНАЛ" if decision == "immediate" else "СИГНАЛ В ДАЙДЖЕСТЕ"
    parts = [
        f"{label} · {score}/100",
        f"{signal['instrument']} · {signal['direction']}",
        f"Источник: {signal['source']}",
        f"Опубликован: {signal['published_at']}",
    ]
    if signal["timeframe"]:
        parts.append(f"Таймфрейм: {signal['timeframe']}")
    if signal["entry_text"]:
        parts.append(f"Вход: {signal['entry_text']}")
    if signal["stop_price"] is not None:
        parts.append(f"Стоп: {signal['stop_price']}")
    try:
        targets = json.loads(signal["target_prices"] or "[]")
    except (TypeError, ValueError):
        targets = []
    if targets:
        parts.append("Цели: " + ", ".join(str(value) for value in targets))
    return "\n".join(parts)


def _verified_futures() -> set[str]:
    """Resolve futures against Finam's active derivatives directory; fail closed."""
    if not os.getenv("FINAM_API_SECRET"):
        return set()
    try:
        client = FinamMarketData()
        client._load_assets()
        verified: set[str] = set()
        for asset in client._assets_metadata or []:
            mic = str(asset.get("mic") or "").upper()
            asset_type = str(asset.get("type") or "").lower()
            if mic not in {"RTSX", "RUSX"} or not (
                "future" in asset_type or asset.get("future_details")
            ):
                continue
            ticker = asset.get("ticker")
            if not ticker:
                continue
            candidate = f"{str(ticker).upper()}@{mic}"
            try:
                resolved = client.resolve_symbol(candidate)
            except (LookupError, ValueError):
                continue
            if resolved.endswith("@" + mic):
                verified.add(candidate)
        return verified
    except Exception as exc:
        # A catalog outage must not turn an unverified contract into an alert.
        print(f"Finam futures verification unavailable: {str(exc)[:200]}")
        return set()


def _evaluate_pending(db: sqlite3.Connection, verified_futures: set[str]) -> int:
    rows = db.execute("""
        SELECT s.*,
               (SELECT COUNT(DISTINCT o.source) FROM signal_observations o
                WHERE o.canonical_signal_id=s.signal_id) AS independent_sources,
               (SELECT COUNT(*) FROM signals ss JOIN virtual_trades t ON t.signal_id=ss.signal_id
                WHERE ss.source=s.source AND t.status='closed') AS source_closed_trades,
               (SELECT AVG(CASE WHEN t.gross_return_pct > 0 THEN 100.0 ELSE 0.0 END)
                FROM signals ss JOIN virtual_trades t ON t.signal_id=ss.signal_id
                WHERE ss.source=s.source AND t.status='closed') AS source_win_rate_pct
        FROM signals s
        WHERE s.published_at IS NOT NULL
          AND s.direction IN ('LONG','SHORT')
          AND (s.instrument LIKE '%@MISX'
               OR s.instrument LIKE '%@RTSX' OR s.instrument LIKE '%@RUSX')
          AND NOT EXISTS (SELECT 1 FROM option_ideas oi WHERE oi.signal_id=s.signal_id)
          AND NOT EXISTS (
              SELECT 1 FROM telegram_notification_state n
              WHERE n.signal_id=s.signal_id AND n.status='sent'
          )
        ORDER BY s.published_at DESC
        LIMIT 500
    """).fetchall()
    changed = 0
    for row in rows:
        source_count = int(row["independent_sources"] or 1)
        result = evaluate_signal(
            dict(row),
            source_closed_trades=int(row["source_closed_trades"] or 0),
            source_win_rate_pct=(float(row["source_win_rate_pct"])
                                 if row["source_win_rate_pct"] is not None else None),
            independent_sources=source_count,
            h1_confirmed=False,
            trend_confirmed=False,
            verified_futures=verified_futures,
        )
        decision = result["decision"]
        score = int(result["score"])
        if decision not in {"immediate", "digest"}:
            db.execute("""
                UPDATE telegram_notification_state
                SET decision=?,score=?,status=CASE WHEN status='sent' THEN 'sent'
                                                   ELSE 'archived' END,
                    updated_at=?
                WHERE signal_id=?
            """, (decision, score, _now(), row["signal_id"]))
            continue
        message = _message(row, score, decision)
        db.execute("""
            INSERT INTO telegram_notification_state
                (signal_id,decision,score,status,message,updated_at)
            VALUES(?,?,?,?,?,?)
            ON CONFLICT(signal_id) DO UPDATE SET
                decision=excluded.decision, score=excluded.score,
                status=CASE WHEN telegram_notification_state.status='sent'
                            THEN 'sent' ELSE 'queued' END,
                message=excluded.message, updated_at=excluded.updated_at
        """, (row["signal_id"], decision, score, "queued", message, _now()))
        changed += 1
    db.commit()
    return changed


def _dispatch_immediate(db: sqlite3.Connection) -> int:
    rows = db.execute("""
        SELECT signal_id,message FROM telegram_notification_state
        WHERE decision='immediate' AND status='queued'
        ORDER BY updated_at,signal_id
    """).fetchall()
    sent = 0
    for row in rows:
        try:
            _send(row["message"])
        except Exception as exc:
            db.execute("UPDATE telegram_notification_state SET last_error=?,updated_at=? WHERE signal_id=?",
                       (str(exc)[:500], _now(), row["signal_id"]))
            db.commit()
            raise
        db.execute("""
            UPDATE telegram_notification_state
            SET status='sent',sent_at=?,updated_at=?,last_error=NULL
            WHERE signal_id=?
        """, (_now(), _now(), row["signal_id"]))
        db.commit()
        sent += 1
    return sent


def _dispatch_digest(db: sqlite3.Connection) -> int:
    rows = db.execute("""
        SELECT signal_id,message FROM telegram_notification_state
        WHERE decision='digest' AND status='queued'
        ORDER BY updated_at,signal_id
    """).fetchall()
    if not rows:
        return 0
    message = "MOEX · ДАЙДЖЕСТ СИГНАЛОВ\n\n" + "\n\n".join(row["message"] for row in rows)
    # Telegram text limit is 4096 characters; split into bounded messages.
    chunks: list[str] = []
    current = "MOEX · ДАЙДЖЕСТ СИГНАЛОВ\n\n"
    for row in rows:
        item = row["message"] + "\n\n"
        if len(current) + len(item) > 3800 and current.strip():
            chunks.append(current.rstrip())
            current = "MOEX · ДАЙДЖЕСТ СИГНАЛОВ (продолжение)\n\n"
        current += item
    if current.strip():
        chunks.append(current.rstrip())
    for chunk in chunks:
        _send(chunk)
    ids = [row["signal_id"] for row in rows]
    db.executemany("""
        UPDATE telegram_notification_state
        SET status='sent',sent_at=?,updated_at=?,last_error=NULL
        WHERE signal_id=?
    """, [(_now(), _now(), signal_id) for signal_id in ids])
    db.commit()
    return len(rows)


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "immediate"
    if mode not in {"immediate", "digest"}:
        raise SystemExit("Usage: python -m signal_hub.telegram_notifier [immediate|digest]")
    db = _connect()
    try:
        verified_futures = _verified_futures()
        evaluated = _evaluate_pending(db, verified_futures)
        sent = _dispatch_immediate(db) if mode == "immediate" else _dispatch_digest(db)
        print(json.dumps({"mode": mode, "evaluated_or_updated": evaluated,
                          "verified_futures": len(verified_futures),
                          "signals_sent": sent}, ensure_ascii=False))
    finally:
        db.close()


if __name__ == "__main__":
    main()
