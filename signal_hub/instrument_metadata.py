from __future__ import annotations

import json
from typing import Any


def describe_instrument(client: Any, instrument: str) -> dict[str, str | None]:
    """Classify from Finam's active catalog; use MIC only as a transparent fallback."""
    raw = str(instrument or "").strip().upper()
    resolved = raw
    asset = None
    source = "не определён"
    if client is not None:
        try:
            resolved = str(client.resolve_symbol(raw)).strip().upper()
            if getattr(client, "_assets_metadata", None) is None:
                client._load_assets()
            for item in client._assets_metadata or []:
                if not isinstance(item, dict):
                    continue
                symbol = str(item.get("symbol") or "").upper()
                ticker = str(item.get("ticker") or "").upper()
                mic = str(item.get("mic") or "").upper()
                name = str(item.get("name") or "").upper()
                if resolved in {symbol, f"{ticker}@{mic}", f"{name}@{mic}"}:
                    asset = item
                    break
        except Exception:
            asset = None

    details = (asset or {}).get("future_details")
    mic = str((asset or {}).get("mic") or resolved.rsplit("@", 1)[-1]).upper()
    asset_type = str((asset or {}).get("type") or "").lower()
    if asset and ("future" in asset_type or details):
        kind, source = "ФЬЮЧЕРС", "каталог Finam"
    elif asset and any(word in asset_type for word in ("stock", "share", "equity")):
        kind, source = "АКЦИЯ", "каталог Finam"
    elif asset and mic == "MISX":
        kind, source = "АКЦИЯ", "каталог Finam, MIC MISX"
    elif asset and mic in {"RTSX", "RUSX", "FORTS"}:
        kind, source = "ФЬЮЧЕРС", "каталог Finam, MIC производных"
    elif mic == "MISX":
        kind, source = "АКЦИЯ", "резервная классификация по MIC"
    elif mic in {"RTSX", "RUSX", "FORTS"}:
        kind, source = "ФЬЮЧЕРС", "резервная классификация по MIC"
    else:
        kind = "НЕ ОПРЕДЕЛЁН"

    underlying = None
    if isinstance(details, dict):
        for key in ("underlying_symbol", "underlying_asset", "underlying_ticker",
                    "base_asset", "underlying", "underlying_name"):
            value = details.get(key)
            if isinstance(value, dict):
                value = value.get("symbol") or value.get("ticker") or value.get("name")
            if value not in (None, ""):
                underlying = str(value)
                break
    return {"instrument_type": kind, "instrument_type_source": source,
            "resolved_instrument": resolved if "@" in resolved else None,
            "underlying_asset": underlying}


def validate_trade_levels(direction: str, entry_price: float | None,
                          stop_price: float | None, target_prices: Any) -> dict[str, Any]:
    """Validate source levels against the actual entry; never rewrite source values."""
    direction = str(direction or "").upper()
    warnings: list[str] = []
    stop_status, target_status = "не задан", "не заданы"
    if entry_price is None or entry_price <= 0:
        if stop_price is not None or target_prices:
            warnings.append("нет корректной цены входа для проверки уровней")
        return {"stop_status": stop_status, "target_status": target_status,
                "level_warnings": warnings}
    if stop_price is not None:
        valid_stop = ((direction == "LONG" and 0 < stop_price < entry_price) or
                      (direction == "SHORT" and stop_price > entry_price))
        stop_status = "корректен относительно входа" if valid_stop else "ПРОВЕРИТЬ: не на той стороне входа"
        if not valid_stop:
            warnings.append("стоп расположен некорректно относительно цены входа")
    try:
        targets = json.loads(target_prices) if isinstance(target_prices, str) else (target_prices or [])
    except (TypeError, ValueError):
        targets = []
        warnings.append("не удалось разобрать список целей")
    if targets:
        valid, invalid = [], []
        for value in targets:
            try:
                number = float(value)
            except (TypeError, ValueError):
                invalid.append(value)
                continue
            if number <= 0:
                invalid.append(value)
            elif ((direction == "LONG" and number > entry_price) or
                  (direction == "SHORT" and number < entry_price)):
                valid.append(number)
            else:
                invalid.append(value)
        target_status = f"{len(valid)} корректных" if valid else "ПРОВЕРИТЬ: нет корректных целей"
        if invalid:
            warnings.append("одна или несколько целей расположены некорректно относительно входа")
    return {"stop_status": stop_status, "target_status": target_status,
            "level_warnings": warnings}
