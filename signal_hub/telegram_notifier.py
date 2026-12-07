from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from urllib.parse import urlencode
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Any

from .finam_marketdata import FinamMarketData
from .signal_filter import evaluate_signal
from .technical_confirmation import analyze_technical_confirmation, calculate_atr_targets
from .instrument_metadata import describe_instrument, validate_trade_levels
from .ledger import count_independent_sources

DB_PATH = os.getenv("SIGNAL_DB_PATH", "data/signals.sqlite3")
TELEGRAM_API = "https://api.telegram.org"
MAX_TECHNICAL_REFRESHES_PER_RUN = 8


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _notification_fingerprint(signal: sqlite3.Row) -> str:
    """Stable identity for the same source event, even if ingestion created two IDs."""
    fields = (
        str(signal["instrument"] or "").strip().upper(),
        str(signal["direction"] or "").strip().upper(),
        str(signal["source"] or "").strip().lower(),
        str(signal["published_at"] or "").strip(),
        str(signal["timeframe"] or "").strip().upper(),
        str(signal["entry_text"] or "").strip().lower(),
        str(signal["stop_price"] if signal["stop_price"] is not None else ""),
        str(signal["target_prices"] or "[]").strip(),
    )
    payload = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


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
    db.execute("""
        CREATE TABLE IF NOT EXISTS telegram_notification_fingerprints (
            fingerprint TEXT PRIMARY KEY,
            signal_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS telegram_technical_cache (
            instrument TEXT PRIMARY KEY,
            fetched_at TEXT NOT NULL,
            long_h1 INTEGER NOT NULL,
            long_trend INTEGER NOT NULL,
            short_h1 INTEGER NOT NULL,
            short_trend INTEGER NOT NULL,
            details TEXT NOT NULL,
            last_error TEXT
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS finam_worker_delivery_state (
            signal_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            last_error TEXT
        )
    """)
    db.commit()
    return db


def _validate_telegram() -> None:
    """Verify bot token and target chat without sending a visible test message."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured")
    for method, params in (("getMe", {}), ("getChat", {"chat_id": chat_id})):
        url = f"{TELEGRAM_API}/bot{token}/{method}"
        if params:
            url += "?" + urlencode(params)
        request = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                result = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            # Never include the request URL: it contains the bot token.
            raise RuntimeError(f"Telegram {method} validation failed: {type(exc).__name__}") from exc
        if not result.get("ok"):
            raise RuntimeError(f"Telegram {method} validation failed")


def _finam_copy_codes(message: str) -> list[str]:
    """Extract only Finam-resolved bare tickers already included in the message."""
    prefix = "Поиск в Финаме:"
    codes: list[str] = []
    for line in message.splitlines():
        if line.startswith(prefix):
            code = line[len(prefix):].strip().upper()
            if code and len(code) <= 256 and code not in codes:
                codes.append(code)
    return codes


def _send(message: str, finam_codes: list[str] | None = None) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured")
    payload_data: dict[str, Any] = {
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": True,
    }
    codes = list(dict.fromkeys(code.strip().upper() for code in (finam_codes or []) if code.strip()))
    if codes:
        payload_data["reply_markup"] = {
            "inline_keyboard": [
                [{"text": f"📋 {code}", "copy_text": {"text": code}}]
                for code in codes
            ]
        }
    payload = json.dumps(payload_data, ensure_ascii=False).encode("utf-8")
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


def _format_moscow_time(value: str) -> str:
    """Format a stored timestamp in the Moscow time zone for Telegram."""
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M МСК")


def _finam_search_code(
    finam_client: FinamMarketData | None, instrument: str
) -> str | None:
    """Return a bare search ticker only when Finam resolves the exact instrument."""
    if finam_client is None:
        return None
    try:
        resolved = str(finam_client.resolve_symbol(instrument)).strip().upper()
    except Exception:
        return None
    ticker, separator, mic = resolved.partition("@")
    if not ticker or not separator or not mic:
        return None
    return ticker


def _message(
    signal: sqlite3.Row, score: int, decision: str,
    finam_client: FinamMarketData | None = None,
    system_targets: dict[str, Any] | None = None,
) -> str:
    label = "СИЛЬНЫЙ СИГНАЛ" if decision == "immediate" else "СИГНАЛ В ДАЙДЖЕСТЕ"
    parts = [
        f"{label} · {score}/100",
        f"{signal['instrument']} · {signal['direction']}",
    ]
    metadata = describe_instrument(finam_client, str(signal["instrument"]))
    parts.append(f"Тип инструмента: {metadata['instrument_type']}")
    if metadata.get("underlying_asset"):
        parts.append(f"Базовый актив: {metadata['underlying_asset']}")
    finam_code = _finam_search_code(finam_client, str(signal["instrument"]))
    if finam_code:
        parts.append(f"Поиск в Финаме: {finam_code}")
    else:
        parts.append(
            "⚠️ Finam не подтвердил инструмент: сигнал публикуется информационно, "
            "без котировки и технического подтверждения"
        )
    parts.extend([
        f"Источник: {signal['source']}",
        f"Опубликован: {_format_moscow_time(signal['published_at'])}",
    ])
    if signal["timeframe"]:
        parts.append(f"Таймфрейм: {signal['timeframe']}")
    if signal["entry_text"]:
        parts.append(f"Вход: {signal['entry_text']}")
    # A live quote is useful context, but it is never a substitute for the
    # source's entry price and must not be used to validate historical levels.
    if signal["entry_price"] is None:
        if system_targets and system_targets.get("reference_price") is not None:
            observed = system_targets.get("observed_at")
            observed_at = _format_moscow_time(observed) if observed else "время неизвестно"
            parts.append(
                f"Текущая цена в Финаме: {system_targets['reference_price']} "
                f"(котировка на {observed_at}; не является ценой входа)"
            )
        elif finam_client is not None and finam_code:
            try:
                quote = finam_client.latest_quote(str(signal["instrument"]))
                observed_at = _format_moscow_time(str(quote["observed_at"]))
                parts.append(
                    f"Текущая цена в Финаме: {quote['price']} "
                    f"(котировка на {observed_at}; не является ценой входа)"
                )
            except Exception as exc:
                parts.append(f"Текущая цена в Финаме: недоступна ({type(exc).__name__})")
        elif not finam_code:
            parts.append("Текущая цена в Финаме: не запрашивалась — инструмент не подтверждён")
    if signal["stop_price"] is not None:
        parts.append(f"Стоп из источника: {signal['stop_price']}")
    try:
        targets = json.loads(signal["target_prices"] or "[]")
    except (TypeError, ValueError):
        targets = []
    if targets:
        parts.append("Цели поставщика: " + ", ".join(str(value) for value in targets))
    else:
        parts.append("Поставщик тейк-профит не указал")
    if system_targets and system_targets.get("available"):
        calculated = system_targets.get("targets") or []
        if len(calculated) == 2:
            reference_at = system_targets.get("observed_at")
            reference_stamp = (
                _format_moscow_time(reference_at) if reference_at else "время неизвестно"
            )
            parts.append(
                "Расчёт системы по H1 ATR(14), не цели поставщика: "
                f"TP1 (1,5 ATR) {calculated[0]} · TP2 (2,5 ATR) {calculated[1]}"
            )
            parts.append(
                f"Ориентир расчёта: {system_targets.get('reference_price')} "
                f"на {reference_stamp}; это не цена входа"
            )
    elif not targets:
        parts.append(
            "⚠️ Расчёт системы недоступен: нет свежей котировки или достаточной "
            "истории закрытых H1-свечей"
        )
    levels = validate_trade_levels(
        signal["direction"], signal["entry_price"], signal["stop_price"], targets
    )
    if signal["entry_price"] is None:
        parts.append("⚠️ Проверка уровней: нет корректной цены входа из источника; текущая котировка Финама не используется для проверки стопа")
    elif levels["level_warnings"]:
        parts.append("⚠️ Проверка уровней: " + "; ".join(levels["level_warnings"]))
    elif signal["stop_price"] is not None:
        parts.append("Проверка стопа: корректен относительно цены входа источника")
    return "\n".join(parts)


def _finam_context() -> tuple[FinamMarketData | None, set[str]]:
    """Load Finam's active directory once; catalog/API failure fails closed."""
    if not os.getenv("FINAM_API_SECRET"):
        return None, set()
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
            candidates = {f"{str(ticker).upper()}@{mic}"}
            if asset.get("name"):
                candidates.add(f"{str(asset['name']).upper()}@{mic}")
            if asset.get("symbol") and "@" in str(asset["symbol"]):
                candidates.add(str(asset["symbol"]).upper())
            for candidate in candidates:
                try:
                    resolved = client.resolve_symbol(candidate)
                except (LookupError, ValueError):
                    continue
                if resolved.endswith("@" + mic):
                    verified.add(candidate)
        return client, verified
    except Exception as exc:
        print(f"Finam market data unavailable; technical checks disabled: {str(exc)[:200]}")
        return None, set()


def _technical_cache_fresh(
    db: sqlite3.Connection, instrument: str, now: datetime
) -> bool:
    row = db.execute(
        "SELECT fetched_at FROM telegram_technical_cache WHERE instrument=?",
        (instrument,),
    ).fetchone()
    if not row:
        return False
    try:
        age = now - datetime.fromisoformat(row["fetched_at"].replace("Z", "+00:00"))
        return age.total_seconds() < 3600
    except (TypeError, ValueError):
        return False


def _technical_for(
    db: sqlite3.Connection,
    client: FinamMarketData | None,
    instrument: str,
    direction: str,
) -> tuple[bool, bool]:
    now = datetime.now(timezone.utc)
    cached = db.execute(
        "SELECT fetched_at,long_h1,long_trend,short_h1,short_trend "
        "FROM telegram_technical_cache WHERE instrument=?",
        (instrument,),
    ).fetchone()
    if cached:
        try:
            age = now - datetime.fromisoformat(cached["fetched_at"].replace("Z", "+00:00"))
            if age.total_seconds() < 3600:
                if direction == "LONG":
                    return bool(cached["long_h1"]), bool(cached["long_trend"])
                return bool(cached["short_h1"]), bool(cached["short_trend"])
        except (TypeError, ValueError):
            pass
    if client is None:
        return False, False

    details: dict[str, Any] = {}
    error = None
    try:
        h1_bars = client.historical_bars(
            instrument, "TIME_FRAME_H1", now - timedelta(days=30), now
        )
        daily_bars = client.historical_bars(
            instrument, "TIME_FRAME_D", now - timedelta(days=365), now
        )
        long_result = analyze_technical_confirmation(h1_bars, daily_bars, "LONG", now=now)
        short_result = analyze_technical_confirmation(h1_bars, daily_bars, "SHORT", now=now)
        details = {"long": long_result, "short": short_result}
        # Target estimation is optional and isolated: quote/ATR failure must not
        # disable otherwise valid H1/trend confirmation.
        try:
            quote = client.latest_quote(instrument)
            reference = float(quote["price"])
            observed = datetime.fromisoformat(
                str(quote["observed_at"]).replace("Z", "+00:00")
            )
            if observed.tzinfo is None:
                observed = observed.replace(tzinfo=timezone.utc)
            quote_age = (now - observed.astimezone(timezone.utc)).total_seconds()
            if not 0 <= quote_age <= 300:
                raise ValueError("Finam quote is stale or future-dated")
            details["atr_targets"] = {
                "LONG": {
                    **calculate_atr_targets(h1_bars, "LONG", reference, now=now),
                    "reference_price": reference,
                    "observed_at": quote["observed_at"],
                },
                "SHORT": {
                    **calculate_atr_targets(h1_bars, "SHORT", reference, now=now),
                    "reference_price": reference,
                    "observed_at": quote["observed_at"],
                },
            }
        except Exception as quote_exc:
            details["atr_target_error"] = type(quote_exc).__name__
    except Exception as exc:
        error = str(exc)[:300]
        details = {"error": error}

    db.execute("""
        INSERT INTO telegram_technical_cache
            (instrument,fetched_at,long_h1,long_trend,short_h1,short_trend,details,last_error)
        VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(instrument) DO UPDATE SET
            fetched_at=excluded.fetched_at,long_h1=excluded.long_h1,
            long_trend=excluded.long_trend,short_h1=excluded.short_h1,
            short_trend=excluded.short_trend,details=excluded.details,
            last_error=excluded.last_error
    """, (
        instrument, now.isoformat(),
        int(bool(details.get("long", {}).get("h1_confirmed"))),
        int(bool(details.get("long", {}).get("trend_confirmed"))),
        int(bool(details.get("short", {}).get("h1_confirmed"))),
        int(bool(details.get("short", {}).get("trend_confirmed"))),
        json.dumps(details, ensure_ascii=False, default=str), error,
    ))
    db.commit()
    selected = details.get(direction.lower(), {})
    return bool(selected.get("h1_confirmed")), bool(selected.get("trend_confirmed"))


def _cached_system_targets(
    db: sqlite3.Connection, instrument: str, direction: str,
) -> dict[str, Any] | None:
    row = db.execute(
        "SELECT details FROM telegram_technical_cache WHERE instrument=?",
        (instrument,),
    ).fetchone()
    if not row:
        return None
    try:
        details = json.loads(row["details"] or "{}")
        result = details.get("atr_targets", {}).get(direction.upper())
    except (TypeError, ValueError, AttributeError):
        return None
    if not isinstance(result, dict) or not result.get("available"):
        return None
    return result


def _evaluate_pending(
    db: sqlite3.Connection,
    verified_futures: set[str],
    finam_client: FinamMarketData | None,
    diagnostics: dict[str, Any] | None = None,
) -> int:
    rows = db.execute("""
        SELECT s.*,
               0 AS independent_sources,
               (SELECT COUNT(*) FROM signals ss JOIN virtual_trades t ON t.signal_id=ss.signal_id
                WHERE ss.source=s.source AND t.status='closed') AS source_closed_trades,
               (SELECT AVG(CASE WHEN t.gross_return_pct > 0 THEN 100.0 ELSE 0.0 END)
                FROM signals ss JOIN virtual_trades t ON t.signal_id=ss.signal_id
                WHERE ss.source=s.source AND t.status='closed') AS source_win_rate_pct
        FROM signals s
        WHERE s.published_at IS NOT NULL
          AND s.direction IN ('LONG','SHORT')
          AND (s.instrument LIKE '%@MISX'
               OR s.instrument LIKE '%@RTSX' OR s.instrument LIKE '%@RUSX'
               OR s.instrument LIKE '%@FORTS')
          AND NOT EXISTS (SELECT 1 FROM option_ideas oi WHERE oi.signal_id=s.signal_id)
          AND NOT EXISTS (
              SELECT 1 FROM paper_tracking_exclusions x WHERE x.signal_id=s.signal_id
          )
          AND NOT EXISTS (
              SELECT 1 FROM telegram_notification_state n
              WHERE n.signal_id=s.signal_id AND n.status='sent'
          )
        ORDER BY s.published_at DESC
        LIMIT 500
    """).fetchall()
    changed = 0
    technical_refreshes = 0
    technical_stats = diagnostics.setdefault("_technical_cache", {
        "max_refreshes_per_run": MAX_TECHNICAL_REFRESHES_PER_RUN,
        "cache_hits": 0,
        "finam_refreshes": 0,
        "deferred_by_refresh_budget": 0,
        "finam_unavailable": 0,
    }) if diagnostics is not None else None
    for row in rows:
        instrument = str(row["instrument"])
        direction = str(row["direction"])
        finam_resolved = _finam_search_code(finam_client, instrument) is not None
        cache_fresh = finam_resolved and _technical_cache_fresh(
            db, instrument, datetime.now(timezone.utc)
        )
        if not finam_resolved:
            h1_confirmed, trend_confirmed = False, False
            if technical_stats is not None:
                technical_stats.setdefault("finam_unresolved", 0)
                technical_stats["finam_unresolved"] += 1
        elif cache_fresh:
            if technical_stats is not None:
                technical_stats["cache_hits"] += 1
            h1_confirmed, trend_confirmed = _technical_for(
                db, finam_client, instrument, direction
            )
        elif finam_client is not None and technical_refreshes < MAX_TECHNICAL_REFRESHES_PER_RUN:
            technical_refreshes += 1
            if technical_stats is not None:
                technical_stats["finam_refreshes"] += 1
            h1_confirmed, trend_confirmed = _technical_for(
                db, finam_client, instrument, direction
            )
        else:
            h1_confirmed, trend_confirmed = False, False
            if technical_stats is not None:
                if finam_client is None:
                    technical_stats["finam_unavailable"] += 1
                else:
                    technical_stats["deferred_by_refresh_budget"] += 1
        system_targets = (
            _cached_system_targets(db, instrument, direction) if finam_resolved else None
        )
        if system_targets:
            db.execute(
                """UPDATE signals
                   SET system_target_prices=?,system_target_reference_price=?,
                       system_target_observed_at=?,system_target_atr=?
                   WHERE signal_id=?""",
                (
                    json.dumps(system_targets.get("targets") or [], ensure_ascii=False),
                    system_targets.get("reference_price"),
                    system_targets.get("observed_at"),
                    system_targets.get("atr"),
                    row["signal_id"],
                ),
            )
        signal_data = dict(row)
        signal_data["independent_sources"] = count_independent_sources(
            db, str(row["signal_id"])
        )
        result = evaluate_signal(
            signal_data,
            source_closed_trades=int(row["source_closed_trades"] or 0),
            source_win_rate_pct=(float(row["source_win_rate_pct"])
                                 if row["source_win_rate_pct"] is not None else None),
            h1_confirmed=h1_confirmed,
            trend_confirmed=trend_confirmed,
            independent_sources=int(signal_data["independent_sources"] or 1),
            verified_futures=verified_futures,
        )
        decision = result["decision"]
        score = int(result["score"])
        if diagnostics is not None:
            source = str(row["source"] or "unknown")
            source_report = diagnostics.setdefault(source, {
                "evaluated": 0, "immediate": 0, "digest": 0,
                "archive": 0, "rejected": 0, "reasons": {},
            })
            source_report["evaluated"] += 1
            source_report[decision] = source_report.get(decision, 0) + 1
            for reason in result.get("reasons", []):
                if reason.startswith("signal age:"):
                    continue
                source_report["reasons"][reason] = source_report["reasons"].get(reason, 0) + 1
        if decision not in {"immediate", "digest"}:
            db.execute("""
                UPDATE telegram_notification_state
                SET decision=?,score=?,status=CASE WHEN status='sent' THEN 'sent'
                                                   ELSE 'archived' END,
                    updated_at=?
                WHERE signal_id=?
            """, (decision, score, _now(), row["signal_id"]))
            continue
        fingerprint = _notification_fingerprint(row)
        reserved = db.execute(
            "INSERT OR IGNORE INTO telegram_notification_fingerprints "
            "(fingerprint,signal_id,created_at) VALUES(?,?,?)",
            (fingerprint, row["signal_id"], _now()),
        )
        if reserved.rowcount == 0:
            existing = db.execute("""
                SELECT n.status
                FROM telegram_notification_fingerprints f
                LEFT JOIN telegram_notification_state n ON n.signal_id=f.signal_id
                WHERE f.fingerprint=?
            """, (fingerprint,)).fetchone()
            existing_status = existing["status"] if existing else None
            if existing_status in {"queued", "sent"}:
                if diagnostics is not None:
                    source_report["fingerprint_duplicates"] = (
                        source_report.get("fingerprint_duplicates", 0) + 1
                    )
                    duplicate_statuses = source_report.setdefault(
                        "fingerprint_duplicate_status", {}
                    )
                    status_key = existing_status or "missing_state"
                    duplicate_statuses[status_key] = (
                        duplicate_statuses.get(status_key, 0) + 1
                    )
                continue
            # Recover a fingerprint whose previous notification was archived or missing.
            # Otherwise a stale reservation can permanently suppress a valid digest item.
            db.execute("""
                UPDATE telegram_notification_fingerprints
                SET signal_id=?, created_at=?
                WHERE fingerprint=?
            """, (row["signal_id"], _now(), fingerprint))
            if diagnostics is not None:
                source_report["fingerprint_recovered"] = (
                    source_report.get("fingerprint_recovered", 0) + 1
                )
        message = _message(row, score, decision, finam_client, system_targets)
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
            _send(row["message"], _finam_copy_codes(row["message"]))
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
    # Telegram text limit is 4096 characters; split into bounded messages.
    chunks: list[tuple[str, list[str]]] = []
    current = "MOEX · ДАЙДЖЕСТ СИГНАЛОВ\n\n"
    current_codes: list[str] = []
    for row in rows:
        item = row["message"] + "\n\n"
        if len(current) + len(item) > 3800 and current.strip():
            chunks.append((current.rstrip(), current_codes))
            current = "MOEX · ДАЙДЖЕСТ СИГНАЛОВ (продолжение)\n\n"
            current_codes = []
        current += item
        for code in _finam_copy_codes(row["message"]):
            if code not in current_codes:
                current_codes.append(code)
    if current.strip():
        chunks.append((current.rstrip(), current_codes))
    for chunk, codes in chunks:
        _send(chunk, codes)
    ids = [row["signal_id"] for row in rows]
    db.executemany("""
        UPDATE telegram_notification_state
        SET status='sent',sent_at=?,updated_at=?,last_error=NULL
        WHERE signal_id=?
    """, [(_now(), _now(), signal_id) for signal_id in ids])
    db.commit()
    return len(rows)


def _forward_worker_pending(
    db: sqlite3.Connection, finam_client: FinamMarketData | None = None,
) -> dict[str, int]:
    """Forward already-approved informational signals to the separate manual-execution Worker."""
    endpoint = os.getenv("FINAM_WORKER_SIGNAL_URL", "").strip()
    secret = os.getenv("FINAM_WORKER_SIGNAL_SECRET", "").strip()
    if not endpoint or not secret:
        return {"forwarded": 0, "skipped_unconfigured": 1,
                "skipped_unresolved": 0, "failed": 0}

    rows = db.execute("""
        SELECT s.signal_id,s.source,s.source_url,s.published_at,s.collected_at,
               s.instrument,s.direction,s.horizon,s.timeframe,s.entry_text,
               s.entry_price,s.stop_price,s.target_prices,
               n.score,n.decision
        FROM telegram_notification_state n
        JOIN signals s ON s.signal_id=n.signal_id
        LEFT JOIN finam_worker_delivery_state d ON d.signal_id=s.signal_id
        WHERE n.status='sent'
          AND d.status IS NOT 'delivered'
          AND s.instrument IS NOT NULL
          AND s.direction IN ('LONG','SHORT')
          AND (s.instrument LIKE '%@MISX'
               OR s.instrument LIKE '%@RTSX' OR s.instrument LIKE '%@RUSX'
               OR s.instrument LIKE '%@FORTS')
          AND NOT EXISTS (SELECT 1 FROM option_ideas o WHERE o.signal_id=s.signal_id)
        ORDER BY n.sent_at,s.signal_id
        LIMIT 100
    """).fetchall()

    forwarded = 0
    skipped_unresolved = 0
    failed = 0
    for row in rows:
        # Telegram publication is independent of Finam resolution. The separate
        # manual-execution handoff is not: never forward an unresolved contract.
        if _finam_search_code(finam_client, str(row["instrument"])) is None:
            skipped_unresolved += 1
            continue
        try:
            targets = json.loads(row["target_prices"] or "[]")
        except (TypeError, ValueError):
            targets = []
        payload = {
            "signal_id": str(row["signal_id"]),
            "source": str(row["source"] or "unknown")[:80],
            "source_url": str(row["source_url"] or ""),
            "published_at": row["published_at"] or row["collected_at"],
            "collected_at": row["collected_at"],
            "instrument": str(row["instrument"] or "").upper(),
            "direction": str(row["direction"] or "").upper(),
            "horizon": row["horizon"],
            "timeframe": row["timeframe"],
            "entry_text": row["entry_text"],
            "entry_price": row["entry_price"],
            "stop_price": row["stop_price"],
            "target_prices": targets if isinstance(targets, list) else [],
            "completeness": "complete" if row["entry_price"] is not None else "incomplete",
            "score": int(row["score"] or 0),
            "decision": str(row["decision"] or ""),
        }
        try:
            request = urllib.request.Request(
                endpoint,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "X-Signal-Ingest-Secret": secret,
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                result = json.loads(response.read().decode("utf-8"))
                if response.status < 200 or response.status >= 300 or not result.get("ok"):
                    raise RuntimeError("Worker rejected signal handoff")
            db.execute("""
                INSERT INTO finam_worker_delivery_state(signal_id,status,updated_at,last_error)
                VALUES(?,'delivered',?,NULL)
                ON CONFLICT(signal_id) DO UPDATE SET
                    status='delivered',updated_at=excluded.updated_at,last_error=NULL
            """, (row["signal_id"], _now()))
            forwarded += 1
        except Exception as exc:
            db.execute("""
                INSERT INTO finam_worker_delivery_state(signal_id,status,updated_at,last_error)
                VALUES(?,'failed',?,?)
                ON CONFLICT(signal_id) DO UPDATE SET
                    status='failed',updated_at=excluded.updated_at,last_error=excluded.last_error
            """, (row["signal_id"], _now(), type(exc).__name__))
            failed += 1
    db.commit()
    return {"forwarded": forwarded, "skipped_unconfigured": 0,
            "skipped_unresolved": skipped_unresolved, "failed": failed}

def _notification_queue_diagnostics(db: sqlite3.Connection) -> dict[str, dict[str, int]]:
    """Count notification states by decision and status without changing the queue."""
    result: dict[str, dict[str, int]] = {}
    rows = db.execute("""
        SELECT decision,status,COUNT(*) AS total
        FROM telegram_notification_state
        GROUP BY decision,status
        ORDER BY decision,status
    """).fetchall()
    for row in rows:
        decision = str(row["decision"] or "unknown")
        status = str(row["status"] or "unknown")
        result.setdefault(decision, {})[status] = int(row["total"])
    return result


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "immediate"
    if mode not in {"immediate", "digest"}:
        raise SystemExit("Usage: python -m signal_hub.telegram_notifier [immediate|digest]")
    db = _connect()
    try:
        _validate_telegram()
        finam_client, verified_futures = _finam_context()
        quality_diagnostics: dict[str, Any] = {}
        evaluated = _evaluate_pending(db, verified_futures, finam_client, quality_diagnostics)
        queue_before_dispatch = _notification_queue_diagnostics(db)
        sent = _dispatch_immediate(db) if mode == "immediate" else _dispatch_digest(db)
        queue_after_dispatch = _notification_queue_diagnostics(db)
        worker_delivery = _forward_worker_pending(db, finam_client)
        print(json.dumps({"mode": mode, "evaluated_or_updated": evaluated,
                          "verified_futures": len(verified_futures),
                          "technical_data_available": finam_client is not None,
                          "telegram_connection_verified": True,
                          "signals_sent": sent,
                          "notification_queue_before_dispatch": queue_before_dispatch,
                          "notification_queue_after_dispatch": queue_after_dispatch,
                          "quality_diagnostics_by_source": quality_diagnostics,
                          "finam_worker_delivery": worker_delivery}, ensure_ascii=False))
    finally:
        db.close()


if __name__ == "__main__":
    main()
