from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from signal_hub.finam_marketdata import FinamMarketData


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


def _classify_asset(asset: dict[str, Any]) -> str | None:
    mic = str(asset.get("mic") or "").upper()
    asset_type = str(asset.get("type") or "").strip().lower()
    if mic == "MISX":
        # Finam currently labels ordinary shares as "equities" (plural).
        # Keep funds/ETFs, bonds and other non-equity assets excluded.
        excluded = ("etf", "fund", "bond", "currency", "index", "depositary")
        if any(token in asset_type for token in excluded):
            return None
        if any(token in asset_type for token in ("stock", "share", "equity", "equities")):
            return "stock"
        return None
    if mic in {"RTSX", "RUSX"} and (
        "future" in asset_type
        or isinstance(asset.get("future_details"), dict)
        or isinstance(asset.get("derivative_details"), dict)
    ):
        return "future"
    return None


def build_graph(client_factory=FinamMarketData):
    """Build a read-only graph. The client factory is injectable for offline tests."""

    def discover_universe(state: ScanState) -> ScanState:
        client = client_factory()
        client.authenticate()
        # Reuse the repository's existing Finam active-instrument catalogue.
        # This is intentionally a universe probe: no quotes, candles, AI calls,
        # persistent state, Telegram delivery, or trading endpoints are touched.
        client._load_assets()
        instruments: list[dict[str, Any]] = []
        seen: set[str] = set()
        mic_counts: Counter[str] = Counter()
        type_counts_by_mic: dict[str, Counter[str]] = {}
        for asset in client._assets_metadata or []:
            if not isinstance(asset, dict) or asset.get("is_archived") or asset.get("is_active") is False:
                continue
            mic_value = str(asset.get("mic") or "<empty>").upper()
            type_value = str(asset.get("type") or "<empty>").strip().lower()
            mic_counts[mic_value] += 1
            type_counts_by_mic.setdefault(mic_value, Counter())[type_value] += 1
            kind = _classify_asset(asset)
            symbol = _qualified_symbol(asset)
            if not kind or not symbol or symbol in seen:
                continue
            try:
                # Confirm that the existing adapter resolves the exact Finam symbol.
                resolved = client.resolve_symbol(symbol)
            except (LookupError, ValueError):
                continue
            seen.add(resolved)
            instruments.append({
                "symbol": resolved,
                "instrument_type": kind,
                "name": str(asset.get("name") or asset.get("ticker") or resolved),
                "mic": str(asset.get("mic") or "").upper(),
                "finam_type": str(asset.get("type") or ""),
            })
        instruments.sort(key=lambda item: (item["instrument_type"], item["symbol"]))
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
            },
        }

    def summarize(state: ScanState) -> ScanState:
        counts = Counter(item["instrument_type"] for item in state.get("instruments", []))
        return {
            **state,
            "counts": {
                "stocks": counts.get("stock", 0),
                "futures": counts.get("future", 0),
                "total": len(state.get("instruments", [])),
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
