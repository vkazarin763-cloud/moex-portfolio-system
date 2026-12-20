"""Read-only calendar spread scenarios for linear futures on one underlying.

No assumption that different expiries converge to the same price.
Both legs are modeled as closed before the nearer contract expires.
Instrument identity, hedge units, currency, fees and quantities must be verified
against contract specifications before supplying real quotes.
"""
from dataclasses import dataclass
from decimal import Decimal
from arbitrage.cash_carry import native_quote, value_per_share
from arbitrage.pricing import Book, Instrument, LegCosts, Result, evaluate, positive, nonnegative, integer


@dataclass(frozen=True)
class CalendarPair:
    underlying: str
    near: Instrument
    far: Instrument
    near_expiry_ms: int
    far_expiry_ms: int

    def __post_init__(self):
        if not isinstance(self.underlying, str) or not self.underlying.strip():
            raise ValueError("common underlying required")
        if self.near.symbol == self.far.symbol or self.near.currency != self.far.currency:
            raise ValueError("distinct same-currency contracts required")
        integer(self.near_expiry_ms, "near_expiry_ms", 1)
        integer(self.far_expiry_ms, "far_expiry_ms", 1)
        if self.far_expiry_ms <= self.near_expiry_ms:
            raise ValueError("far expiry must follow near expiry")


@dataclass(frozen=True)
class CalendarScenario:
    direction: str
    holding_ms: int
    entry_spread_per_unit: Decimal
    exit_spread_per_unit: Decimal
    result: Result


def calendar_scenario(
    pair: CalendarPair, near_book: Book, far_book: Book, *,
    direction: str, holding_ms: int, exit_near_value: Decimal,
    exit_far_spread: Decimal, near_costs: LegCosts, far_costs: LegCosts,
    financing_per_bundle: Decimal, reserve_per_bundle: Decimal,
    now_ms: int, max_age_ms: int, max_skew_ms: int, max_bundles: int,
) -> CalendarScenario:
    """Evaluate an explicitly assumed executable closing spread (far - near).

    The exit prices are scenario inputs, not predicted market prices. Costs
    are per matched bundle for the whole horizon. Margin and variation
    margin cash requirements are not estimated here. No expiry settlement,
    roll or physical delivery is modeled.
    """
    integer(now_ms, "now_ms", 1)
    integer(holding_ms, "holding_ms", 1)
    if now_ms + holding_ms >= pair.near_expiry_ms:
        raise ValueError("exit must precede near expiry")
    positive(exit_near_value, "exit_near_value")
    if not isinstance(exit_far_spread, Decimal) or not exit_far_spread.is_finite():
        raise ValueError("invalid exit spread")
    nonnegative(financing_per_bundle, "financing_per_bundle")
    nonnegative(reserve_per_bundle, "reserve_per_bundle")
    exit_n = native_quote(pair.near, exit_near_value)
    exit_f = native_quote(pair.far, exit_near_value + exit_far_spread)

    if direction == "long_near_short_far":
        long, short, lb, sb = pair.near, pair.far, near_book, far_book
        lp, sp, lc, sc = exit_n, exit_f, near_costs, far_costs
        spread = value_per_share(pair.far, far_book.bid) - value_per_share(pair.near, near_book.ask)
    elif direction == "short_near_long_far":
        long, short, lb, sb = pair.far, pair.near, far_book, near_book
        lp, sp, lc, sc = exit_f, exit_n, far_costs, near_costs
        spread = value_per_share(pair.far, far_book.ask) - value_per_share(pair.near, near_book.bid)
    else:
        raise ValueError("unknown direction")
    result = evaluate(long, short, lb, sb, exit_long_bid=lp, exit_short_ask=sp,
                      long_costs=lc, short_costs=sc,
                      other_cost_per_bundle=reserve_per_bundle,
                      carry_cost_per_bundle=financing_per_bundle,
                      now_ms=now_ms, max_age_ms=max_age_ms,
                      max_skew_ms=max_skew_ms, max_bundles=max_bundles)
    return CalendarScenario(direction, holding_ms, spread, exit_far_spread, result)
