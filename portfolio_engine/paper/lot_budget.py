"""Indicative stock capacity, in whole lots. Never authorizes execution."""
from decimal import Decimal as D, ROUND_CEILING

ISSUER = D(".10")
SECTOR = D(".25")
RESERVE = D(".20")
EXCHANGE = D(".0003")  # Same taker estimate as the pilot's risk_cost_report.
SELL = D(".0028")


def ceil_cash(amount):
    return amount.quantize(D(".01"), rounding=ROUND_CEILING)


def capacity(*, initial, equity, available, sector_used, bid, ask, lot,
             short=False, short_apr=None, depth_shares=None):
    """Inputs in RUB except for share counts. Unknown depth gives a budget ceiling only."""
    amounts = initial, equity, available, sector_used, bid, ask
    if (any(not isinstance(x, D) or not x.is_finite() for x in amounts)
            or initial <= 0 or sector_used < 0 or not 0 < bid <= ask
            or ask > bid * D("1.005") or type(lot) is not int or lot <= 0
            or type(short) is not bool
            or (depth_shares is not None and (type(depth_shares) is not int or depth_shares < 0))
            or (short and (not isinstance(short_apr, D) or not short_apr.is_finite() or short_apr <= 0))):
        raise ValueError("invalid_capacity_inputs")
    if equity <= 0 or available <= 0:
        return 0
    cash = available - ceil_cash(equity * RESERVE)
    budget = min(min(initial, equity) * ISSUER, equity * SECTOR - sector_used, cash)
    if budget <= 0:
        return 0
    high = int(budget // (lot * ask))
    if depth_shares is not None:
        high = min(high, depth_shares // lot)
    # Include modeled entry friction and a one-day borrow buffer for shorts.
    # Actual accrual and fees stay in the ledger, never debit the buffer twice.
    low = 0
    while low < high:
        n = (high + low + 1) // 2
        value = n * lot * ask
        required = value + ceil_cash(value * EXCHANGE)
        if short:
            proceeds = n * lot * bid
            required += value - proceeds + ceil_cash(proceeds * SELL)
            required += ceil_cash(value * short_apr / 365)
        if required <= budget:
            low = n
        else:
            high = n - 1
    return low


def sectors_by_issuer(screen):
    if screen.get("research_only") is not True or screen.get("trading_enabled") is not False:
        raise ValueError("paper_sector_source")
    sectors = {}
    for row in screen["rows"]:
        issuer, code = row["issuer_key"], row.get("gics")
        if not issuer or issuer in sectors:
            raise ValueError("invalid_sector_key")
        sectors[issuer] = (f"GICS-{code}" if type(code) is int and
                           code in (10,15,20,25,30,35,40,45,50,55,60) else None)
    return sectors
