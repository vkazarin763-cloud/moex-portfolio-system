"""Private, read-only FinamTrade snapshot check. Never constructs or submits an order."""
from datetime import datetime
from decimal import Decimal as D

from .experimental import quote_at
from .lot_budget import capacity


def rub(row):
    if row["currency"] != "RUB" or type(row["amount"]) not in (int, float, str, D):
        raise ValueError("rub_required")
    value = D(str(row["amount"]))
    if not value.is_finite() or value < 0:
        raise ValueError("invalid_amount")
    return value


def preview(account, orders, market, directions, now):
    """Count independent affordability scenarios on a flat cash account, never sum them."""
    def blocked(reason):
        return dict(trading_enabled=False, status="blocked", reason=reason)

    try:
        for response in (account, orders, market):
            meta = response["meta"]
            if meta.get("is_delayed", False) is not False or meta.get("has_more", False) is not False:
                return blocked("delayed_or_partial")
        for response in (account, orders):
            stamp = datetime.fromisoformat(response["meta"]["as_of"])
            if not 0 <= (now-stamp).total_seconds() <= 30:
                return blocked("stale_account_or_orders")
        book, = account["items"]
        if (book["status"] != "ACCOUNT_ACTIVE" or book["type"] != "UNION"
                or book.get("positions", []) != [] or orders["rows"] != []
                or orders["meta"]["total"] != 0 or orders["meta"]["has_more"] is not False):
            return blocked("requires_flat_account_and_empty_orders")
        cash, = book["cash"]
        nav = rub(book["equity"])
        margin = book["portfolio_mc"]
        if nav <= 0 or rub(cash) != nav or rub(margin["initial_margin"]) or rub(margin["maintenance_margin"]):
            return blocked("cash_not_reconciled")
        free = min(nav, rub(margin["available_cash"]))
        counts = dict(multiple=0, single=0, unaffordable=0, unavailable=0, shorts_excluded=0)
        by_symbol = {item["symbol"]:item for item in market["items"]}
        if not directions or len(by_symbol) != len(market["items"]) or set(by_symbol) != set(directions):
            return blocked("unmatched_symbols")
        for symbol, side in directions.items():
            if side == "SHORT":
                counts["shorts_excluded"] += 1
                continue
            if side != "LONG":
                return blocked("unknown_direction")
            item = by_symbol[symbol]
            info, q = item.get("instrument") or {}, item.get("quote") or {}
            lot = info.get("lot_size")
            pair = quote_at(dict(timestamp=q.get("as_of"), bid=str(q.get("bid")),
                                 ask=str(q.get("ask"))), now, max_age_seconds=30)
            if (not symbol.endswith("@MISX") or info.get("exchange") != "MISX"
                    or info.get("currency") != "RUB" or info.get("category") != "Акции"
                    or type(lot) is not int or lot < 1 or not pair):
                counts["unavailable"] += 1
                continue
            n = capacity(initial=nav, equity=nav, available=free, sector_used=D(0),
                         bid=pair[0], ask=pair[1], lot=lot)
            counts["multiple" if n > 1 else "single" if n else "unaffordable"] += 1
        return dict(trading_enabled=False, status="capacity_only", counts=counts,
                    positions_field_present="positions" in book)
    except (ArithmeticError, KeyError, TypeError, ValueError, AttributeError):
        return blocked("incomplete_snapshot")
