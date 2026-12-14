from __future__ import annotations

from typing import Any


def classify_asset(asset: dict[str, Any]) -> str | None:
    mic = str(asset.get("mic") or "").upper()
    asset_type = str(asset.get("type") or "").strip().lower()
    if mic == "MISX":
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


def select_top_futures(instruments: list[dict[str, Any]],
                       activity: dict[str, dict[str, float]],
                       limit: int = 20) -> list[dict[str, Any]]:
    """Keep active contracts ranked by MOEX turnover, trades and open interest."""
    by_finam_ticker = {
        str(item["symbol"]).upper().split("@", 1)[0]: item
        for item in instruments
    }
    ranked = []
    for moex_symbol, metrics in activity.items():
        ticker = str(moex_symbol).upper().split("@", 1)[0]
        item = by_finam_ticker.get(ticker)
        if item is None:
            continue
        ranked.append((metrics["turnover_rub"], metrics["trades"],
                       metrics["open_interest"], ticker, item, metrics))
    ranked.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    return [
        {**item, "moex_activity": {
            "turnover_rub": turnover, "trades": trades,
            "open_interest": open_interest,
        }, "universe_rank_source": "MOEX_ISS_FORTS_MARKETDATA"}
        for turnover, trades, open_interest, _ticker, item, _metrics in ranked[:max(0, limit)]
    ]
