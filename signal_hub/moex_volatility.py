from __future__ import annotations

import base64
import hashlib
import os
import ssl
import tempfile
from pathlib import Path
from typing import Any

import certifi
import requests


BASE_URL = "https://iss.moex.com/iss"
REQUEST_TIMEOUT = 15
MOEX_ROOT_CA_URL = "https://gu-st.ru/content/Other/doc/russian_trusted_root_ca.cer"
# SHA-256 fingerprint published for the official Russian Trusted Root CA.
# Never turn off TLS verification; trust only this pinned root certificate.
MOEX_ROOT_CA_SHA256 = "d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31"


def _install_moex_root_ca(session: requests.Session) -> str:
    """Download and pin the official NCA root CA, then extend certifi's bundle."""
    response = requests.get(MOEX_ROOT_CA_URL, timeout=10)
    response.raise_for_status()
    raw = response.content
    if not raw:
        raise ValueError("MOEX root CA download returned an empty file")
    if b"-----BEGIN CERTIFICATE-----" in raw:
        pem = raw
        der = ssl.PEM_cert_to_DER_cert(raw.decode("ascii"))
    else:
        der = raw
        pem = ssl.DER_cert_to_PEM_cert(raw)
    fingerprint = hashlib.sha256(der).hexdigest()
    if fingerprint != MOEX_ROOT_CA_SHA256:
        raise ValueError(
            "MOEX root CA fingerprint mismatch; refusing to trust downloaded certificate"
        )
    with open(certifi.where(), "rb") as source:
        bundle = source.read().rstrip() + b"\\n" + pem
    handle = tempfile.NamedTemporaryFile(prefix="moex-ca-", suffix=".pem", delete=False)
    try:
        handle.write(bundle)
        handle.flush()
        return handle.name
    finally:
        handle.close()


def _table(payload: dict[str, Any], name: str) -> list[dict[str, Any]]:
    block = payload.get(name) or {}
    columns = block.get("columns") or []
    rows = block.get("data") or []
    if not isinstance(columns, list) or not isinstance(rows, list):
        raise ValueError(f"MOEX ISS {name} table has an invalid shape")
    return [
        dict(zip(columns, row))
        for row in rows
        if isinstance(row, (list, tuple)) and len(row) == len(columns)
    ]


def _number(row: dict[str, Any], *names: str) -> float | None:
    for name in names:
        value = row.get(name)
        try:
            if value not in (None, ""):
                return float(value)
        except (TypeError, ValueError):
            continue
    return None


def _market_leaders(
    session: requests.Session,
    path: str,
    market_kind: str,
    limit: int,
) -> list[dict[str, Any]]:
    response = session.get(
        f"{BASE_URL}{path}",
        params={"iss.meta": "off", "iss.only": "securities,marketdata"},
        headers={
            "User-Agent": "moex-portfolio-system/1.0 (+https://github.com/vkazarin763-cloud/moex-portfolio-system)",
            "Accept": "application/json",
        },
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    securities = _table(payload, "securities")
    marketdata = _table(payload, "marketdata")
    reference = {
        str(row.get("SECID") or "").upper(): row
        for row in securities
        if row.get("SECID")
    }
    leaders = []
    for quote in marketdata:
        secid = str(quote.get("SECID") or "").strip().upper()
        if not secid:
            continue
        static = reference.get(secid, {})
        last = _number(quote, "LAST")
        high = _number(quote, "HIGH")
        low = _number(quote, "LOW")
        open_price = _number(quote, "OPEN")
        previous = _number(
            static,
            "PREVSETTLEPRICE" if market_kind == "futures" else "PREVPRICE",
            "PREVPRICE",
        )
        basis = previous or open_price
        if not last or last <= 0 or not high or not low or not basis or basis <= 0:
            continue
        trades = _number(quote, "NUMTRADES") or 0
        volume = _number(quote, "VOLTODAY", "VOLUME") or 0
        turnover = _number(quote, "VALTODAY", "VALUE") or 0
        open_interest = _number(quote, "OPENPOSITION")
        if trades <= 0 and volume <= 0:
            continue
        if market_kind == "futures" and (open_interest is None or open_interest <= 0):
            continue
        range_pct = max(0.0, high - low) / basis * 100
        change_pct = _number(quote, "LASTCHANGEPRCNT", "SETTLETOPREVSETTLEPRC")
        if change_pct is None:
            change_pct = (last - basis) / basis * 100
        leaders.append({
            "secid": secid,
            "range_pct": round(range_pct, 5),
            "change_pct": round(change_pct, 5),
            "turnover": turnover,
            "volume": volume,
            "num_trades": int(trades),
            "open_interest": open_interest,
        })
    leaders.sort(
        key=lambda item: (
            round(item["range_pct"], 5),
            item["turnover"],
            item["num_trades"],
            round(abs(item["change_pct"]), 5),
        ),
        reverse=True,
    )
    return leaders[:limit]


def fetch_moex_volatility_leaders(
    session: requests.Session | None = None,
    share_limit: int = 300,
    futures_limit: int = 800,
) -> dict[str, Any]:
    """Fetch public MOEX ISS market snapshots and rank active shares/futures by intraday range."""
    http = session or requests.Session()
    owned_ca_bundle = None
    if session is None:
        try:
            owned_ca_bundle = _install_moex_root_ca(http)
            http.verify = owned_ca_bundle
        except Exception as exc:
            diagnostics = {
                "source": "public MOEX ISS",
                "status": "unavailable",
                "shares": {"market": "shares/TQBR", "status": "unavailable",
                           "reason": f"TLS trust setup failed: {type(exc).__name__}: {str(exc)[:300]}",
                           "leaders": []},
                "futures": {"market": "futures/forts", "status": "unavailable",
                            "reason": f"TLS trust setup failed: {type(exc).__name__}: {str(exc)[:300]}",
                            "leaders": []},
            }
            return diagnostics
    diagnostics: dict[str, Any] = {
        "source": "public MOEX ISS",
        "status": "available",
        "shares": {"market": "shares/TQBR", "leaders": []},
        "futures": {"market": "futures/forts", "leaders": []},
    }
    try:
        shares = _market_leaders(
            http,
            "/engines/stock/markets/shares/boards/TQBR/securities.json",
            "shares",
            share_limit,
        )
        diagnostics["shares"]["leaders"] = shares
        diagnostics["shares"]["returned"] = len(shares)
    except Exception as exc:
        diagnostics["shares"] = {
            "market": "shares/TQBR",
            "status": "unavailable",
            "reason": f"{type(exc).__name__}: {str(exc)[:300]}",
            "leaders": [],
        }
    try:
        futures = _market_leaders(
            http,
            "/engines/futures/markets/forts/securities.json",
            "futures",
            futures_limit,
        )
        diagnostics["futures"]["leaders"] = futures
        diagnostics["futures"]["returned"] = len(futures)
    except Exception as exc:
        diagnostics["futures"] = {
            "market": "futures/forts",
            "status": "unavailable",
            "reason": f"{type(exc).__name__}: {str(exc)[:300]}",
            "leaders": [],
        }
    if diagnostics["shares"].get("status") == "unavailable" and diagnostics["futures"].get("status") == "unavailable":
        diagnostics["status"] = "unavailable"
    if owned_ca_bundle:
        try:
            os.unlink(owned_ca_bundle)
        except OSError:
            pass
    return diagnostics


def map_moex_leaders_to_finam(
    leaders: list[dict[str, Any]],
    assets: list[dict[str, Any]],
    market_kind: str,
) -> list[str]:
    """Map MOEX SECID values only to exact, active Finam ticker/name identities."""
    by_identity: dict[str, str] = {}
    for asset in assets:
        if asset.get("is_archived") or asset.get("is_active") is False:
            continue
        mic = str(asset.get("mic") or "").upper()
        kind = str(asset.get("type") or "").strip().lower()
        raw_ticker = str(asset.get("ticker") or "").strip()
        ticker = raw_ticker.upper()
        if not ticker:
            continue
        if market_kind == "shares":
            if mic != "MISX" or kind not in {"equities", "share", "shares", "stock"}:
                continue
            by_identity[ticker] = f"{raw_ticker}@{mic}"
        else:
            if kind not in {"future", "futures", "type_future", "type_futures"}:
                continue
            for alias in (asset.get("name"), asset.get("symbol"), ticker):
                normalized = str(alias or "").strip().upper()
                if normalized:
                    by_identity[normalized] = f"{raw_ticker}@{mic}" if mic else raw_ticker
    result = []
    seen = set()
    for leader in leaders:
        secid = str(leader.get("secid") or "").strip().upper()
        symbol = by_identity.get(secid)
        if symbol and symbol not in seen:
            result.append(symbol)
            seen.add(symbol)
    return result


def prioritize_rotating_sample(
    rotating_sample: list[str],
    priority_symbols: list[str],
    limit: int,
) -> list[str]:
    """Put live MOEX volatility leaders first while preserving rotating fallback coverage."""
    selected = []
    seen = set()
    for symbol in priority_symbols + rotating_sample:
        if symbol in seen:
            continue
        selected.append(symbol)
        seen.add(symbol)
        if len(selected) >= limit:
            break
    return selected
