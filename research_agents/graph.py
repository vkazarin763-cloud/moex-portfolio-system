from __future__ import annotations

import os
from collections import Counter
from datetime import datetime, timezone
from typing import Any, TypedDict

import requests
from langgraph.graph import END, START, StateGraph

from signal_hub.finam_marketdata import FinamMarketData
from research_agents.universe import classify_asset, select_top_futures


MOEX_SHARES_SECURITIES_URLS = (
    # Broad shares table, then the official primary-board table and daily
    # securities-listing feed. Every source must expose SECID + LISTLEVEL.
    "https://iss.moex.com/iss/engines/stock/markets/shares/securities.json",
    "https://www.moex.com/iss/engines/stock/markets/shares/securities.json",
    "https://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities.json",
    "https://www.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities.json",
    "https://iss.moex.com/iss/statistics/engines/stock/securitieslisting.json",
    "https://www.moex.com/iss/statistics/engines/stock/securitieslisting.json",
)
MOEX_FUTURES_MARKETDATA_URLS = (
    "https://iss.moex.com/iss/engines/futures/markets/forts/securities.json",
    "https://www.moex.com/iss/engines/futures/markets/forts/securities.json",
)
DEFAULT_MAX_FUTURES = 20


class ScanState(TypedDict, total=False):
    instruments: list[dict[str, Any]]
    counts: dict[str, int]
    status: str
    created_at: str
    metadata_diagnostics: dict[str, Any]


def _qualified_symbol(asset: dict[str, Any]) -> str | None:
    symbol = asset.get("symbol")
    ticker = asset.get("ticker")
    mic = str(asset.get("mic") or "").upper()
    if ticker and mic and (not symbol or "@" not in str(symbol)):
        symbol = f"{ticker}@{mic}"
    if not symbol:
        return None
    value = str(symbol).strip().upper()
    return value if "@" in value else None


def _request_moex_table(urls: tuple[str, ...], block_name: str,
                        params: dict[str, str], timeout: int = 15) -> tuple[dict[str, Any], str]:
    errors = []
    for url in urls:
        try:
            response = requests.get(
                url, params=params,
                headers={"User-Agent": "Mozilla/5.0 (compatible; moex-portfolio-system/1.0)"},
                timeout=timeout,
            )
            response.raise_for_status()
            payload = response.json()
            block = payload.get(block_name)
            if not isinstance(block, dict) or not isinstance(block.get("columns"), list) or not isinstance(block.get("data"), list):
                raise ValueError(f"MOEX response has no valid {block_name} table")
            return block, url
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {str(exc)[:160]}")
    raise RuntimeError("MOEX data unavailable: " + " | ".join(errors))


def _load_moex_listing_levels() -> tuple[dict[str, int], dict[str, Any]]:
    """Load authoritative MOEX listing levels; never treat an outage as permission to scan unknown shares."""
    try:
        errors = []
        block = None
        source_url = None
        # Some ISS routes publish the listing table under different endpoint
        # families. Accept a fallback only when its schema contains LISTLEVEL.
        for endpoint in MOEX_SHARES_SECURITIES_URLS:
            try:
                block, source_url = _request_moex_table(
                    (endpoint,), "securities", {"iss.meta": "off"}, timeout=15
                )
                if "SECID" in block["columns"] and "LISTLEVEL" in block["columns"]:
                    break
                raise ValueError("MOEX securities table has no SECID/LISTLEVEL columns")
            except Exception as endpoint_exc:
                errors.append(f"{endpoint}: {type(endpoint_exc).__name__}: {str(endpoint_exc)[:160]}")
                block = None
        if block is None:
            raise RuntimeError("all official listing endpoints failed: " + " | ".join(errors))
        columns, rows = block["columns"], block["data"]
        secid_index, level_index = columns.index("SECID"), columns.index("LISTLEVEL")
        levels: dict[str, int] = {}
        for row in rows:
            try:
                ticker, level = str(row[secid_index]).strip().upper(), int(row[level_index])
            except (TypeError, ValueError, IndexError):
                continue
            if ticker and level in (1, 2, 3):
                levels[ticker] = level
        if not levels:
            raise ValueError("MOEX returned no valid LISTLEVEL rows")
        return levels, {
            "status": "loaded", "source": "MOEX_ISS_LISTLEVEL",
            "source_url": source_url, "securities_with_listing_level": len(levels),
            "fallback_endpoints_configured": len(MOEX_SHARES_SECURITIES_URLS),
            "schema_validated": True,
        }
    except Exception as exc:
        return {}, {
            "status": "unavailable", "source": "MOEX_ISS_LISTLEVEL",
            "error": f"{type(exc).__name__}: {str(exc)[:500]}",
            "fallback_endpoints_configured": list(MOEX_SHARES_SECURITIES_URLS),
            "fallback": "fail_closed_no_shares_without_confirmed_level_1_or_2",
        }


def _load_moex_futures_activity() -> tuple[dict[str, dict[str, float]], dict[str, Any]]:
    """Read current MOEX FORTS activity. Empty result is fail-closed, not a Finam-universe fallback."""
    try:
        block, source_url = _request_moex_table(
            MOEX_FUTURES_MARKETDATA_URLS, "marketdata",
            {"iss.meta": "off", "iss.only": "marketdata",
             "marketdata.columns": "SECID,VALTODAY,NUMTRADES,OPENPOSITION"},
            timeout=15,
        )
        columns, rows = block["columns"], block["data"]
        indexes = {name: columns.index(name) for name in ("SECID", "VALTODAY", "NUMTRADES", "OPENPOSITION")}
        activity: dict[str, dict[str, float]] = {}
        for row in rows:
            try:
                symbol = str(row[indexes["SECID"]]).strip().upper()
                turnover = float(row[indexes["VALTODAY"]] or 0)
                trades = float(row[indexes["NUMTRADES"]] or 0)
                open_interest = float(row[indexes["OPENPOSITION"]] or 0)
            except (TypeError, ValueError, IndexError):
                continue
            if symbol and turnover > 0 and trades > 0:
                activity[symbol] = {
                    "turnover_rub": turnover, "trades": trades,
                    "open_interest": open_interest,
                }
        if not activity:
            raise ValueError("MOEX returned no futures with positive turnover and trade count")
        return activity, {
            "status": "loaded", "source": "MOEX_ISS_FORTS_MARKETDATA",
            "source_url": source_url, "active_contracts": len(activity),
        }
    except Exception as exc:
        return {}, {
            "status": "unavailable", "source": "MOEX_ISS_FORTS_MARKETDATA",
            "error": f"{type(exc).__name__}: {str(exc)[:500]}",
            "endpoints_attempted": list(MOEX_FUTURES_MARKETDATA_URLS),
            "required_fields": ["SECID", "VALTODAY", "NUMTRADES", "OPENPOSITION"],
            "fallback": "fail_closed_no_futures_without_confirmed_exchange_activity",
        }


def _listing_priority(instrument: dict[str, Any]) -> tuple[int, str]:
    level = instrument.get("listing_level")
    return ((level - 1) if level in (1, 2) else 2, instrument["symbol"])


def build_graph(client_factory=FinamMarketData):
    """Build a read-only graph using only MOEX level 1/2 shares and top active futures."""

    def discover_universe(state: ScanState) -> ScanState:
        client = client_factory()
        client.authenticate()
        client._load_assets()
        listing_levels, listing_diagnostics = _load_moex_listing_levels()
        futures_activity, futures_diagnostics = _load_moex_futures_activity()
        stocks: list[dict[str, Any]] = []
        futures: list[dict[str, Any]] = []
        seen: set[str] = set()
        mic_counts: Counter[str] = Counter()
        type_counts_by_mic: dict[str, Counter[str]] = {}
        excluded_listing_counts: Counter[str] = Counter()
        for asset in client._assets_metadata or []:
            if not isinstance(asset, dict) or asset.get("is_archived") or asset.get("is_active") is False:
                continue
            mic_value = str(asset.get("mic") or "<empty>").upper()
            type_value = str(asset.get("type") or "<empty>").strip().lower()
            mic_counts[mic_value] += 1
            type_counts_by_mic.setdefault(mic_value, Counter())[type_value] += 1
            kind = classify_asset(asset)
            symbol = _qualified_symbol(asset)
            if not kind or not symbol or symbol in seen:
                continue
            try:
                resolved = client.resolve_symbol(symbol)
            except (LookupError, ValueError):
                continue
            seen.add(resolved)
            ticker = str(asset.get("ticker") or resolved.split("@", 1)[0]).strip().upper()
            item = {
                "symbol": resolved,
                "instrument_type": kind,
                "name": str(asset.get("name") or asset.get("ticker") or resolved),
                "mic": str(asset.get("mic") or "").upper(),
                "finam_type": str(asset.get("type") or ""),
            }
            if kind == "stock":
                level = listing_levels.get(ticker)
                if level not in (1, 2):
                    excluded_listing_counts[str(level) if level in (1, 2, 3) else "unknown"] += 1
                    continue
                stocks.append({
                    **item, "listing_level": level,
                    "listing_level_source": "MOEX_ISS_LISTLEVEL",
                })
            else:
                futures.append(item)

        try:
            max_futures = max(0, min(100, int(os.getenv("RESEARCH_MAX_FUTURES", str(DEFAULT_MAX_FUTURES)))))
        except ValueError:
            max_futures = DEFAULT_MAX_FUTURES
        selected_futures = select_top_futures(futures, futures_activity, max_futures)
        instruments = sorted(stocks, key=_listing_priority) + selected_futures
        return {
            **state,
            "instruments": instruments,
            "status": "UNIVERSE_DISCOVERED" if instruments else "EMPTY_UNIVERSE",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "metadata_diagnostics": {
                "mic_counts": dict(mic_counts),
                "type_counts_by_mic": {
                    mic: dict(counts.most_common(30))
                    for mic, counts in type_counts_by_mic.items()
                },
                "listing_levels_included": dict(Counter(str(x["listing_level"]) for x in stocks)),
                "shares_excluded_by_listing_level": dict(excluded_listing_counts),
                "listing_level_metadata": listing_diagnostics,
                "futures_activity": futures_diagnostics,
                "futures_candidates_before_ranking": len(futures),
                "futures_selected": len(selected_futures),
                "futures_limit": max_futures,
                "futures_ranked_by": ["turnover_rub", "trades", "open_interest"],
                "scan_priority": ["stocks_listing_level_1", "stocks_listing_level_2", "top_futures_by_moex_activity"],
            },
        }

    def summarize(state: ScanState) -> ScanState:
        counts = Counter(item["instrument_type"] for item in state.get("instruments", []))
        listing_counts = Counter(
            str(item.get("listing_level") or "unknown")
            for item in state.get("instruments", [])
            if item.get("instrument_type") == "stock"
        )
        return {
            **state,
            "counts": {
                "stocks": counts.get("stock", 0),
                "futures": counts.get("future", 0),
                "total": len(state.get("instruments", [])),
                "stocks_listing_level_1": listing_counts.get("1", 0),
                "stocks_listing_level_2": listing_counts.get("2", 0),
                "stocks_listing_level_3": 0,
                "stocks_listing_level_unknown": 0,
            },
            "status": "PASS" if state.get("instruments") else "EMPTY_UNIVERSE",
        }

    builder = StateGraph(ScanState)
    builder.add_node("discover_universe", discover_universe)
    builder.add_node("summarize", summarize)
    builder.add_edge(START, "discover_universe")
    builder.add_edge("discover_universe", "summarize")
    builder.add_edge("summarize", END)
    return builder.compile()
