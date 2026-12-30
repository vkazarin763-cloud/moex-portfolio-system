"""Dated MOEX changes relative to the locked 20 December inventory.

Public decisions https://www.moex.com/n107457 and https://www.moex.com/n106091
affect the research universe only. An aggregate diff is never an identity proof.
"""
from collections import Counter
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

MSK = ZoneInfo("Europe/Moscow")
SMLT_CHANGE = datetime(2026, 12, 25, tzinfo=MSK)
EUTR_STOP = datetime(2026, 12, 30, tzinfo=MSK)


def active(instruments, at):
    if not at.tzinfo:
        raise ValueError("timezone_required")
    result = {}
    for item in instruments:
        t = item["secid"]
        if t in result:
            raise ValueError("duplicate_ticker")
        if t == "EUTR" and at >= EUTR_STOP:
            if (item["isin"], item["boardid"]) != ("RU000A1002V2", "TQBR"):
                raise ValueError("unexpected_eutr_identity")
            continue
        if t == "SMLT" and at >= SMLT_CHANGE:
            if (item["isin"], item["boardid"], item["listlevel"]) != ("RU000A0ZZG02", "TQBR", 1):
                raise ValueError("unexpected_smlt_identity")
            item = dict(item, listlevel=3)
        result[t] = item
    return result


def reconcile(instruments, listing, captured, now):
    """Match only the reviewed delta. An unexpected change holds the entire refresh."""
    try:
        observed = datetime.fromisoformat(listing["observed_at"])
        if not (listing["status"] == "complete" and observed <= captured <= now
                and (now-observed).total_seconds() <= 86400):
            return False
        current = active(instruments, observed)
        if current != active(instruments, now):
            return False
        removed = sorted(i["secid"] for i in instruments if i["secid"] not in current)
        changed = sorted(i["secid"] for i in instruments
                         if i["secid"] in current and current[i["secid"]] != i)
        levels = dict(Counter(str(row["listlevel"]) for row in current.values()))
        return (listing["added"] == [] and listing["removed"] == removed
                and listing["changed_identity_or_listing"] == changed
                and listing["universe_requires_reconciliation"] is bool(removed or changed)
                and listing["shares"] == len(current)
                and listing["unchanged"] == len(current)-len(changed)
                and listing["by_level"] == levels)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return False


def listing_block(ticker, at, level):
    if ticker == "EUTR" and at >= EUTR_STOP:
        return "outside_current_listing"
    if ticker == "SMLT" and at >= SMLT_CHANGE and level != 3:
        return "listing_changed"
    return None


def matches_board(instrument, row):
    return bool(instrument and row and instrument["secid"] == row.get("SECID")
                and instrument["boardid"] == row.get("BOARDID") == "TQBR"
                and instrument["isin"] and instrument["isin"] == row.get("ISIN")
                and type(row.get("LISTLEVEL")) is int
                and row["LISTLEVEL"] == instrument["listlevel"] in (1, 2, 3)
                and type(row.get("LOTSIZE")) is int and row["LOTSIZE"] > 0)


def broker_listing(instruments, exchange, broker, at):
    """Join independently observed TQBR rows to the same instrument and broker lot."""
    reference = active(instruments, at)
    market = {}
    for row in exchange:
        t = row["SECID"]
        if not t or t in market:
            raise ValueError("ambiguous_market_row")
        market[t] = row
    result = []
    for item in broker:
        t = item["ticker"]
        row = market.get(t)
        match = (matches_board(reference.get(t), row) and item.get("isin") == row["ISIN"]
                 and item.get("symbol") == t+"@MISX" and item.get("lot_match") is True)
        if match:
            try:
                match = Decimal(str(item.get("trade_lot_size"))) == row["LOTSIZE"]
            except ArithmeticError:
                match = False
        result.append(dict(ticker=t, identity_match=match,
                           listing_level=row["LISTLEVEL"] if match else None,
                           listing_observed=match, nonqualified_confirmed=False, execution_allowed=False))
    return result
