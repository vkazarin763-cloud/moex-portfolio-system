"""Read-only Finam WebSocket adapter. No trading or network side effects."""
import json
from datetime import datetime
from decimal import Decimal
from impulse_hunter.ws_wire import normalize_book

ACTIONS = {"ACTION_UNSPECIFIED": 0, "ACTION_REMOVE": 1,
           "ACTION_ADD": 2, "ACTION_UPDATE": 3}

def decimal_value(value):
    return Decimal(value["value"] if isinstance(value, dict) else value)

def decode(raw, symbols):
    """Validate the entire envelope before returning any frames."""
    msg = json.loads(raw)
    if msg.get("type") == "ERROR":
        raise ValueError("provider error")
    if msg.get("type") != "DATA":
        return []
    if msg.get("subscription_type") != "ORDER_BOOK":
        raise ValueError("unexpected subscription")
    payload = msg["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    if payload.get("error"):
        raise ValueError("payload error")
    if "order_book" in payload and "orderBook" in payload and payload["order_book"] != payload["orderBook"]:
        raise ValueError("conflicting book aliases")
    books = payload.get("order_book", payload.get("orderBook"))
    if isinstance(books, dict):
        books = [books]
    if not isinstance(books, list) or not books:
        raise ValueError("missing books")
    frames = []
    for book in books:
        b = normalize_book(book)
        if b["symbol"] not in symbols:
            raise ValueError("unexpected symbol")
        rows = []
        for row in b["rows"]:
            side = "buy_size" if "buy_size" in row else "sell_size"
            stamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                raise ValueError("timezone required")
            rows.append((side, decimal_value(row["price"]), decimal_value(row[side]),
                         ACTIONS[row["action"]], row["mpid"], stamp.timestamp()))
        frames.append((b["symbol"], b["is_data_snapshot"], rows))
    return frames
