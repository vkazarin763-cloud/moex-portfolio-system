from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, TypedDict

import requests
from langgraph.graph import END, START, StateGraph

from signal_hub.finam_marketdata import FinamMarketData
from research_agents.universe import classify_asset


MOEX_SHARES_SECURITIES_URL = (
    "https://iss.moex.com/iss/engines/stock/markets/shares/securities.json"
)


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


def _load_moex_listing_levels() -> tuple[dict[str, int], dict[str, Any]]:
    """Load official MOEX LISTLEVEL metadata in one bulk request; fail open on outages."""
    try:
        response = requests.get(
            MOEX_SHARES_SECURITIES_URL,
            params={"iss.meta": "off"},
            timeout=12,
        )
        response.raise_for_status()
        block = response.json().get("securities", {})
        columns = block.get("columns", [])
        rows = block.get("data", [])
        secid_index = columns.index("SECID")
        level_index = columns.index("LISTLEVEL")
        levels: dict[str, int] = {}
        for row in rows:
            try:
                ticker = str(row[secid_index]).strip().upper()
                level = int(row[level_index])
            except (TypeError, ValueError, IndexError):
                continue
            if ticker and level in (1, 2, 3):
                levels[ticker] = level
        return levels, {
            "status": "loaded",
            "source": "MOEX_ISS_LISTLEVEL",
            "securities_with_listing_level": len(levels),
        }
    except Exception as exc:
        return {}, {
            "status": "unavailable",
            "source": "MOEX_ISS_LISTLEVEL",
            "error": f"{type(exc).__name__}: {str(exc)[:180]}",
            "fallback": "unknown_listing_level_retained_after_known_tiers",
        }


def _listing_priority(instrument: dict[str, Any]) -> tuple[int, str]:
    if instrument.get("instrument_type") == "future":
        return (4, instrument["symbol"])
    level = instrument.get("listing_level")
    if level in (1, 2, 3):
        return (level - 1, instrument["symbol"])
    return (3, instrument["symbol"])


def build_graph(client_factory=FinamMarketData):
    """Build a read-only graph. The client factory is injectable for offline tests."""

    def discover_universe(state: ScanState) -> ScanState:
        client = client_factory()
        client.authenticate()
        client._load_assets()
        listing_levels, listing_diagnostics = _load_moex_listing_levels()
        instruments: list[dict[str, Any]] = []
        seen: set[str] = set()
        mic_counts: Counter[str] = Counter()
        type_counts_by_mic: dict[str, Counter[str]] = {}
        listing_counts: Counter[str] = Counter()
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
            listing_level = listing_levels.get(ticker) if kind == "stock" else None
            if kind == "stock":
                listing_counts[str(listing_level) if listing_level else "unknown"] += 1
            instruments.append({
                "symbol": resolved,
                "instrument_type": kind,
                "name": str(asset.get("name") or asset.get("ticker") or resolved),
                "mic": str(asset.get("mic") or "").upper(),
                "finam_type": str(asset.get("type") or ""),
                "listing_level": listing_level,
                "listing_level_source": "MOEX_ISS_LISTLEVEL" if listing_level else None,
            })
        instruments.sort(key=_listing_priority)
        return {
            **state,
            "instruments": instruments,
            "status": "UNIVERSE_DISCOVERED",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "metadata_diagnostics": {
                "mic_counts": dict(mic_counts),
                "type_counts_by_mic": {
                    mic: dict(counts.most_common(30))
                    for mic, counts in type_counts_by_mic.items()
                },
                "listing_levels": dict(listing_counts),
                "listing_level_metadata": listing_diagnostics,
                "scan_priority": [
                    "stocks_listing_level_1",
                    "stocks_listing_level_2",
                    "stocks_listing_level_3",
                    "stocks_listing_level_unknown",
                    "futures_separate",
                ],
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
                "stocks_listing_level_3": listing_counts.get("3", 0),
                "stocks_listing_level_unknown": listing_counts.get("unknown", 0),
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
