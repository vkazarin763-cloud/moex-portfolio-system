from __future__ import annotations

import os
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import requests

MOEX_ISS = "https://iss.moex.com/iss"
MOSCOW = ZoneInfo("Europe/Moscow")

# Official MOEX sector indices. Constituents are discovered from ISS at runtime,
# rather than from a hand-maintained ticker-to-sector list.
SECTOR_INDEXES = {
    "MOEXOG": "Нефть и газ",
    "MOEXEU": "Электроэнергетика",
    "MOEXMM": "Металлы и добыча",
    "MOEXFN": "Финансы",
    "MOEXCN": "Потребительский сектор",
    "MOEXCH": "Химия",
    "MOEXTN": "Транспорт",
    "MOEXIT": "Информационные технологии",
    "MOEXRE": "Недвижимость",
    "MOEXTL": "Телекоммуникации",
}


def _table_rows(payload: dict[str, Any], table_name: str) -> list[dict[str, Any]]:
    table = payload.get(table_name) or {}
    if not isinstance(table, dict):
        return []
    columns = table.get("columns") or []
    data = table.get("data") or []
    if not isinstance(columns, list) or not isinstance(data, list):
        return []
    return [
        dict(zip(columns, row))
        for row in data
        if isinstance(row, (list, tuple))
    ]


def _get_json(session: requests.Session, path: str, params: dict[str, Any]) -> dict[str, Any]:
    response = None
    for attempt in range(3):
        try:
            response = session.get(
                f"{MOEX_ISS}{path}",
                params={**params, "iss.meta": "off"},
                timeout=12,
                # The workflow combines the system trust store with the pinned
                # Russian root. Never disable certificate verification.
                verify=os.getenv("MOEX_CA_BUNDLE") or os.getenv("REQUESTS_CA_BUNDLE") or True,
            )
            response.raise_for_status()
            break
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            if attempt == 2:
                raise
            time.sleep(0.25 * (attempt + 1))
    if response is None:
        raise RuntimeError("MOEX ISS request did not return a response")
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("MOEX ISS returned a non-object response")
    return payload


def _index_trend(
    session: requests.Session, index_id: str, now: datetime
) -> dict[str, Any]:
    today_moscow = now.astimezone(MOSCOW).date()
    payload = _get_json(
        session,
        f"/history/engines/stock/markets/index/securities/{index_id}.json",
        {
            "from": (today_moscow - timedelta(days=180)).isoformat(),
            "till": today_moscow.isoformat(),
            "limit": 100,
        },
    )
    rows = _table_rows(payload, "history")
    by_date: dict[date, float] = {}
    for row in rows:
        try:
            raw_date = row.get("TRADEDATE") or row.get("tradeDate")
            raw_close = row.get("CLOSE") if "CLOSE" in row else row.get("close")
            if not raw_date or raw_close in (None, ""):
                continue
            stamp = date.fromisoformat(str(raw_date)[:10])
            close = float(raw_close)
            # Only completed daily observations are used; today's partial value
            # must never be treated as a closed candle.
            if stamp >= today_moscow or close <= 0:
                continue
            by_date[stamp] = close
        except (TypeError, ValueError, OverflowError):
            continue

    observations = sorted(by_date.items())
    if len(observations) < 55:
        return {
            "available": False,
            "reason": "недостаточно закрытых дневных данных",
            "bars": len(observations),
        }

    last_date, last_close = observations[-1]
    if (today_moscow - last_date).days > 5:
        return {
            "available": False,
            "reason": "последние данные индекса устарели",
            "bars": len(observations),
            "last_date": last_date.isoformat(),
        }

    closes = [value for _, value in observations]
    ema20 = closes[0]
    ema50 = closes[0]
    alpha20 = 2.0 / 21.0
    alpha50 = 2.0 / 51.0
    for value in closes[1:]:
        ema20 = alpha20 * value + (1.0 - alpha20) * ema20
        ema50 = alpha50 * value + (1.0 - alpha50) * ema50

    if last_close > ema20 and ema20 > ema50:
        direction = "UP"
    elif last_close < ema20 and ema20 < ema50:
        direction = "DOWN"
    else:
        direction = "NEUTRAL"

    prior_5 = closes[-6] if len(closes) >= 6 else closes[0]
    prior_20 = closes[-21] if len(closes) >= 21 else closes[0]
    return {
        "available": True,
        "index": index_id,
        "direction": direction,
        "last_date": last_date.isoformat(),
        "close": round(last_close, 4),
        "return_5d_pct": round((last_close / prior_5 - 1.0) * 100.0, 3),
        "return_20d_pct": round((last_close / prior_20 - 1.0) * 100.0, 3),
        "bars": len(observations),
        "method": "закрытые дневные значения; EMA20/EMA50",
    }


def _sector_membership(
    session: requests.Session, index_id: str, as_of: date
) -> set[str]:
    payload = _get_json(
        session,
        f"/statistics/engines/stock/markets/index/analytics/{index_id}.json",
        {"date": as_of.isoformat(), "limit": 1000},
    )
    rows = _table_rows(payload, "analytics")
    symbols: set[str] = set()
    for row in rows:
        for field in ("SECID", "TICKER", "ticker", "secid"):
            value = row.get(field)
            if value:
                symbols.add(str(value).strip().upper())
    return symbols


def fetch_market_context(
    candidates: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Fetch MOEX broad/sector context once per collection run, without AI calls.

    The broad IMOEX trend is available to stock and futures candidates. Stock
    sector membership is resolved from the current official MOEX ISS index
    constituents; only sector indices represented by this run's candidates
    need their own history request.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    own_session = session is None
    http = session or requests.Session()

    instruments: dict[str, tuple[str, str]] = {}
    for candidate in candidates:
        instrument = str(candidate.get("instrument") or "").strip().upper()
        direction = str(candidate.get("direction") or "").strip().upper()
        signal_id = str(candidate.get("signal_id") or "")
        if instrument and direction in {"LONG", "SHORT"} and signal_id:
            instruments[signal_id] = (instrument, direction)

    tickers = {
        instrument.split("@", 1)[0]
        for instrument, _ in instruments.values()
        if instrument.endswith("@MISX")
    }
    diagnostics = {
        "source": "MOEX ISS",
        "membership_indexes_checked": 0,
        "history_indexes_checked": 0,
        "errors": [],
    }
    index_contexts: dict[str, dict[str, Any]] = {}
    sector_by_ticker: dict[str, str] = {}

    try:
        try:
            index_contexts["IMOEX"] = _index_trend(http, "IMOEX", current)
            diagnostics["history_indexes_checked"] += 1
        except Exception as exc:
            diagnostics["errors"].append({
                "index": "IMOEX", "stage": "history", "error": str(exc)[:200]
            })
            index_contexts["IMOEX"] = {
                "available": False, "reason": "данные IMOEX недоступны"
            }

        if tickers:
            as_of = current.astimezone(MOSCOW).date()
            for index_id in SECTOR_INDEXES:
                try:
                    members = _sector_membership(http, index_id, as_of)
                    diagnostics["membership_indexes_checked"] += 1
                    for ticker in tickers.intersection(members):
                        sector_by_ticker.setdefault(ticker, index_id)
                except Exception as exc:
                    diagnostics["errors"].append({
                        "index": index_id, "stage": "membership",
                        "error": str(exc)[:200],
                    })

        needed_sectors = sorted(set(sector_by_ticker.values()))
        for index_id in needed_sectors:
            try:
                index_contexts[index_id] = _index_trend(http, index_id, current)
                diagnostics["history_indexes_checked"] += 1
            except Exception as exc:
                diagnostics["errors"].append({
                    "index": index_id, "stage": "history",
                    "error": str(exc)[:200],
                })
                index_contexts[index_id] = {
                    "available": False, "reason": "данные сектора недоступны"
                }

        by_signal_id: dict[str, dict[str, Any]] = {}
        broad = index_contexts.get("IMOEX") or {"available": False}
        for signal_id, (instrument, direction) in instruments.items():
            ticker, _, mic = instrument.partition("@")
            sector_id = sector_by_ticker.get(ticker) if mic == "MISX" else None
            sector = index_contexts.get(sector_id) if sector_id else None
            observations = []
            if broad.get("available"):
                observations.append(broad.get("direction"))
            if sector and sector.get("available"):
                observations.append(sector.get("direction"))

            expected = "UP" if direction == "LONG" else "DOWN"
            opposite = "DOWN" if direction == "LONG" else "UP"
            aligned: bool | None
            if mic in {"RTSX", "RUSX"}:
                # IMOEX is informational for futures until the exact underlying
                # is resolved from verified contract metadata; never reject a
                # currency/commodity future using an unrelated equity index.
                aligned = None
            elif mic == "MISX" and sector and sector.get("available"):
                # A stock gets a directional gate only when its official sector
                # is known. The broad index is added as a second confirmation
                # when available; a missing sector never becomes a false veto.
                if observations and all(value == expected for value in observations):
                    aligned = True
                elif observations and all(value == opposite for value in observations):
                    aligned = False
                else:
                    aligned = None
            else:
                aligned = None

            reliable = bool(observations)
            def compact(index_data: dict[str, Any] | None) -> dict[str, Any] | None:
                if not index_data or not index_data.get("available"):
                    return None
                return {
                    "index": index_data.get("index"),
                    "direction": index_data.get("direction"),
                    "last_date": index_data.get("last_date"),
                    "return_5d_pct": index_data.get("return_5d_pct"),
                    "return_20d_pct": index_data.get("return_20d_pct"),
                }

            sector_compact = compact(sector)
            if sector_compact:
                sector_compact["name"] = SECTOR_INDEXES[sector_id]
            by_signal_id[signal_id] = {
                "reliable": reliable,
                "aligned": aligned,
                "source": "MOEX ISS",
                "as_of": max(
                    [item["last_date"] for item in [broad, sector or {}]
                     if item.get("available") and item.get("last_date")],
                    default=None,
                ),
                "market": compact(broad),
                "sector": sector_compact,
                "instrument_class": "stock" if mic == "MISX" else "futures",
                "reasons": (
                    ["Общий рынок и сектор согласуются с направлением сигнала"]
                    if aligned is True else
                    ["Общий рынок и сектор движутся против направления сигнала"]
                    if aligned is False else
                    ["Для фьючерса общий индекс справочный; базовый актив не сопоставлен"]
                    if mic in {"RTSX", "RUSX"} else
                    ["Контекст смешанный или недостаточно данных для однозначного вывода"]
                ),
            }

        return {
            "source": "MOEX ISS",
            "as_of": current.isoformat(),
            "by_signal_id": by_signal_id,
            "index_contexts": index_contexts,
            "sector_membership_resolved": len(sector_by_ticker),
            "diagnostics": diagnostics,
        }
    finally:
        if own_session:
            http.close()
