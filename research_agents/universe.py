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
