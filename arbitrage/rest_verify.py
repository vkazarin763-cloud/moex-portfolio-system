"""Independent REST/WS top-of-book comparison, diagnostic only.

Agreement is evidence of consistency during a local request interval, not
proof of exchange freshness, sequence continuity or absence of cached data.
Never replace source timestamps or enable trading on the strength of a match.
"""
from decimal import Decimal
from arbitrage.finam_wire import field, normalize_book
from arbitrage.market_data import OrderBookState
from arbitrage.pricing import integer


def fingerprint(state):
    """Exact raw sizes at the best prices, not floored or interpreted as lots."""
    if not state.ready:
        return None
    bids = [(p, q) for (side, p, _), (q, _) in state.levels.items()
            if side == "buy_size"]
    asks = [(p, q) for (side, p, _), (q, _) in state.levels.items()
            if side == "sell_size"]
    if not bids or not asks:
        return None
    bid, ask = max(p for p, _ in bids), min(p for p, _ in asks)
    if bid >= ask:
        return None
    return (bid, ask, sum(q for p,q in bids if p == bid),
            sum(q for p,q in asks if p == ask))


def rest_fingerprint(symbol, payload):
    if field(payload, "symbol", "symbol") != symbol:
        raise ValueError("REST symbol mismatch")
    book = field(payload, "orderbook", "orderBook")
    if not isinstance(book, dict):
        raise ValueError("REST book invalid")
    if "symbol" in book and book["symbol"] != symbol:
        raise ValueError("nested symbol mismatch")
    raw = {"symbol": symbol, "is_data_snapshot": True, "rows": book["rows"]}
    state = OrderBookState(symbol, Decimal("1"))
    state.apply(normalize_book(raw))
    return fingerprint(state)


def compare(before, after, rest, *, revision_before, revision_after,
            elapsed_ms, max_rtt_ms):
    integer(elapsed_ms, "elapsed_ms")
    integer(max_rtt_ms, "max_rtt_ms", 1)
    if before is None or after is None or rest is None:
        return "missing_book"
    if elapsed_ms > max_rtt_ms:
        return "slow_rest"
    if revision_before != revision_after or before != after:
        return "ws_changed_during_request"
    if before == rest:
        return "price_and_raw_size_match"
    if before[:2] == rest[:2]:
        return "price_only_match"
    return "price_mismatch"
