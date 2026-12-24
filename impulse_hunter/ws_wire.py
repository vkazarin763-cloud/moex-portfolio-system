"""Strict adapter for the documented Finam protobuf JSON book representation.

No assumptions about broker order quantities, tradeability, or currency conversion.
Accept only explicit snake_case/camelCase aliases; fail closed on conflicts.
"""
from decimal import Decimal
from datetime import datetime

def decimal_value(value):
    if isinstance(value, dict):
        value = value["value"]
    if not isinstance(value, str):
        raise ValueError("expected exact decimal string")
    result = Decimal(value)
    if not result.is_finite():
        raise ValueError("nonfinite decimal")
    return result

def timestamp_ms(value):
    if not isinstance(value, str):
        raise ValueError("expected RFC3339 timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.timestamp() <= 0:
        raise ValueError("invalid timestamp")
    return int(parsed.timestamp() * 1000)


_MISSING = object()
_ACTION = {0: "ACTION_UNSPECIFIED", 1: "ACTION_REMOVE",
           2: "ACTION_ADD", 3: "ACTION_UPDATE"}


def field(obj, snake, camel, default=_MISSING):
    if not isinstance(obj, dict):
        raise ValueError("object required")
    if snake in obj and camel in obj and obj[snake] != obj[camel]:
        raise ValueError("conflicting field aliases")
    if snake in obj:
        return obj[snake]
    if camel in obj:
        return obj[camel]
    if default is not _MISSING:
        return default
    raise ValueError("required field missing")


def normalize_book(book):
    symbol = field(book, "symbol", "symbol")
    if not isinstance(symbol, str) or not symbol:
        raise ValueError("invalid symbol")
    snapshot = field(book, "is_data_snapshot", "isDataSnapshot", False)
    if type(snapshot) is not bool:
        raise ValueError("invalid snapshot flag")
    rows = field(book, "rows", "rows", [])
    if not isinstance(rows, list):
        raise ValueError("invalid rows")
    result = []
    for row in rows:
        price = field(row, "price", "price")
        stamp = field(row, "timestamp", "timestamp")
        decimal_value(price)
        timestamp_ms(stamp)
        out = {"price": price, "timestamp": stamp}
        for snake, camel in (("buy_size", "buySize"), ("sell_size", "sellSize")):
            if snake in row or camel in row:
                size = field(row, snake, camel)
                decimal_value(size)
                out[snake] = size
        if sum(k in out for k in ("buy_size", "sell_size")) != 1:
            raise ValueError("ambiguous row side")
        action = field(row, "action", "action", "ACTION_UNSPECIFIED")
        if type(action) is int:
            action = _ACTION.get(action)
        if not isinstance(action, str) or action not in _ACTION.values():
            raise ValueError("invalid action")
        out["action"] = action
        mpid = field(row, "mpid", "mpid", "")
        if not isinstance(mpid, str):
            raise ValueError("invalid participant id")
        out["mpid"] = mpid
        result.append(out)
    return {"symbol": symbol, "is_data_snapshot": snapshot, "rows": result}
