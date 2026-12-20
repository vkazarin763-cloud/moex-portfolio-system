"""Read-only Finam order-book state from documented StreamOrderBook rows.

Input is a snake_case JSON representation of a StreamOrderBook message.
The caller must validate subscription identity, clear on disconnect and
normalize the source quantity units using verified instrument metadata.
"""
from datetime import datetime
from decimal import Decimal
from collections import defaultdict

from arbitrage.pricing import Book, positive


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
    if parsed.tzinfo is None:
        raise ValueError("timezone required")
    result = int(parsed.timestamp() * 1000)
    if result <= 0:
        raise ValueError("invalid timestamp")
    return result


class OrderBookState:
    def __init__(self, symbol, source_units_per_lot):
        positive(source_units_per_lot, "source_units_per_lot")
        self.symbol = symbol
        self.units_per_lot = source_units_per_lot
        self.clear()

    def clear(self):
        self.ready = False
        self.levels = {}
        self.last_timestamp = 0

    def apply(self, message):
        """Apply one atomic message or invalidate on ambiguity/error."""
        try:
            self._apply(message)
        except Exception:
            self.clear()
            raise

    def _apply(self, message):
        if message["symbol"] != self.symbol:
            raise ValueError("unexpected symbol")
        snapshot = message.get("is_data_snapshot", False)
        if type(snapshot) is not bool:
            raise ValueError("invalid snapshot flag")
        if not snapshot and not self.ready:
            raise ValueError("delta before snapshot")
        levels = {} if snapshot else self.levels.copy()
        latest = 0 if snapshot else self.last_timestamp
        for row in message["rows"]:
            sides = [side for side in ("buy_size", "sell_size") if side in row]
            if len(sides) != 1:
                raise ValueError("ambiguous row side")
            side = sides[0]
            price = decimal_value(row["price"])
            positive(price, "price")
            size = decimal_value(row[side])
            if size < 0:
                raise ValueError("negative size")
            stamp = timestamp_ms(row["timestamp"])
            latest = max(latest, stamp)
            key = (side, price, row.get("mpid", ""))
            # Source timestamps describe individual levels, not a global
            # sequence number. Compare only with the same existing level.
            if not snapshot and key in levels and stamp < levels[key][1]:
                raise ValueError("out-of-order delta")
            action = row.get("action", "ACTION_UNSPECIFIED")
            if snapshot:
                # Live Finam snapshots may label full levels ACTION_UPDATE.
                if action not in ("ACTION_UNSPECIFIED", "ACTION_ADD", "ACTION_UPDATE"):
                    raise ValueError("unexpected snapshot action")
                if key in levels or size <= 0:
                    raise ValueError("ambiguous snapshot level")
                levels[key] = (size, stamp)
            elif action == "ACTION_REMOVE":
                if key not in levels:
                    raise ValueError("remove for unknown level")
                del levels[key]
            elif action in ("ACTION_ADD", "ACTION_UPDATE"):
                if (action == "ACTION_ADD") == (key in levels):
                    raise ValueError("inconsistent delta action")
                if size <= 0:
                    raise ValueError("nonpositive delta size")
                levels[key] = (size, stamp)
            else:
                raise ValueError("unknown delta action")
        self.levels = levels
        self.last_timestamp = latest
        self.ready = True

    def best(self):
        """Return executable top of book; no synthetic timestamps or sizes.

        Conservative age: oldest component at either best price. Unchanged
        resting levels can become stale, deliberately rejecting candidates.
        """
        if not self.ready:
            return None
        sides = defaultdict(lambda: defaultdict(list))
        for (side, price, _), value in self.levels.items():
            sides[side][price].append(value)
        bids, asks = sides["buy_size"], sides["sell_size"]
        if not bids or not asks:
            return None
        bid, ask = max(bids), min(asks)
        if bid >= ask:
            return None
        bl, al = bids[bid], asks[ask]
        bq = int(sum(size for size, _ in bl) // self.units_per_lot)
        aq = int(sum(size for size, _ in al) // self.units_per_lot)
        if min(bq, aq) < 1:
            return None
        return Book(self.symbol, bid, ask, bq, aq,
                    min(stamp for _, stamp in bl + al))
