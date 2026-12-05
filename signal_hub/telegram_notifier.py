from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from .finam_marketdata import FinamMarketData
from .signal_filter import evaluate_signal
from .technical_confirmation import analyze_technical_confirmation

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
            candidate = f"{str(ticker).upper()}@{mic}"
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


def _technical_for(
    db: sqlite3.Connection,
    client: FinamMarketData | None,
    instrument: str,
    direction: str,
) -> tuple[bool, bool]:
    if client is None:
        return False, False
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
    h1_ok = trend_ok = False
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
        h1_ok = bool(long_result["h1_confirmed"] if direction == "LONG"
                     else short_result["h1_confirmed"])
        trend_ok = bool(long_result["trend_confirmed"] if direction == "LONG"
                        else short_result["trend_confirmed"])
        details = {"long": long_result, "short": short_result}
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
    return h1_ok, trend_ok

