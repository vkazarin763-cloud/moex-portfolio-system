"""Convert quote fields without inventing missing prices or volume."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

def normalize_quote(raw, symbols):
    if not isinstance(raw, dict) or raw.get("symbol") not in symbols:
        raise ValueError("unexpected quote symbol")
    stamp = raw.get("timestamp")
    if not isinstance(stamp, str):
        raise ValueError("missing quote timestamp")
    source = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if source.tzinfo is None:
        raise ValueError("naive quote timestamp")
    snapshot = raw.get("is_data_snapshot", raw.get("isDataSnapshot", False))
    if type(snapshot) is not bool or any(type(raw[k]) is not bool for k in ("is_data_snapshot", "isDataSnapshot") if k in raw):
        raise ValueError("missing snapshot flag")
    if "is_data_snapshot" in raw and "isDataSnapshot" in raw and raw["is_data_snapshot"] != raw["isDataSnapshot"]:
        raise ValueError("conflicting snapshot flags")
    fields = {}
    for key in ("last", "bid", "ask", "volume"):
        if key not in raw:
            continue
        value = raw[key]
        if isinstance(value, dict):
            value = value.get("value")
        if not isinstance(value, str):
            raise ValueError("invalid decimal representation")
        try:
            number = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("invalid quote decimal") from exc
        if not number.is_finite() or number < 0:
            raise ValueError("invalid quote value")
        fields[key] = number
    return raw["symbol"], source.astimezone(timezone.utc), snapshot, fields
