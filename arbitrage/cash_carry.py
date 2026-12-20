"""Research-only dated stock/future cash-and-carry scenario.

No trade signals, broker calls, or claims of guaranteed convergence.
Input instruments and book quantities must already be verified and normalized.
"""
from dataclasses import dataclass
from decimal import Decimal
from math import lcm

from arbitrage.pricing import (
    Book, Instrument, LegCosts, Result, evaluate, positive, nonnegative, integer,
)

D = Decimal


@dataclass(frozen=True)
class DatedPair:
    stock: Instrument
    future: Instrument
    expiry_ms: int

    def __post_init__(self):
        if self.stock.symbol == self.future.symbol or self.stock.currency != self.future.currency:
            raise ValueError("distinct same-currency instruments required")
        integer(self.expiry_ms, "expiry_ms", 1)

    @property
    def bundle_units(self):
        return lcm(self.stock.hedge_units_per_lot, self.future.hedge_units_per_lot)


@dataclass(frozen=True)
class CarryCosts:
    # Amounts per matched bundle over the modeled holding period, in RUB
    # (or the common settlement currency). Dividends are a signed NET receipt.
    funding: Decimal
    borrow: Decimal
    dividends_received: Decimal
    other: Decimal

    def __post_init__(self):
        for name in ("funding", "borrow", "other"):
            nonnegative(getattr(self, name), name)
        if not isinstance(self.dividends_received, Decimal) or not self.dividends_received.is_finite():
            raise ValueError("invalid signed dividend receipt")

    @property
    def net(self):
        return self.funding + self.borrow - self.dividends_received


@dataclass(frozen=True)
class Scenario:
    direction: str
    holding_ms: int
    entry_basis_per_share: Decimal
    terminal_basis_per_share: Decimal
    result: Result


def value_per_share(instrument, price):
    positive(price, "quote")
    return price * instrument.pnl_multiplier / instrument.hedge_units_per_lot


def native_quote(instrument, value):
    positive(value, "terminal value per underlying unit")
    return value * instrument.hedge_units_per_lot / instrument.pnl_multiplier


def dated_scenario(
    pair: DatedPair, stock_book: Book, future_book: Book, *,
    direction: str, settlement_stock: Decimal, settlement_future_basis: Decimal,
    stock_costs: LegCosts, future_costs: LegCosts, carry: CarryCosts,
    now_ms: int, max_age_ms: int, max_skew_ms: int, max_bundles: int,
) -> Scenario:
    """Model closing both legs at explicit terminal economic values.

    settlement_stock and settlement_future_basis are currency per underlying
    unit. The latter is future minus stock at exit; zero is a convergence
    assumption, not a promise. Carry must include dividend tax, financing,
    stock borrow and other applicable costs for this direction and period.
    Exit fees are estimated from these scenario values; physical delivery
    and actual settlement rules require separate validation.
    """
    integer(now_ms, "now_ms", 1)
    if now_ms >= pair.expiry_ms:
        raise ValueError("contract expired")
    positive(settlement_stock, "settlement_stock")
    if not isinstance(settlement_future_basis, Decimal) or not settlement_future_basis.is_finite():
        raise ValueError("invalid terminal basis")
    terminal_stock = native_quote(pair.stock, settlement_stock)
    terminal_future = native_quote(pair.future, settlement_stock + settlement_future_basis)
    if direction == "cash_and_carry":
        long, short = pair.stock, pair.future
        lb, sb = stock_book, future_book
        lp, sp = terminal_stock, terminal_future
        lc, sc = stock_costs, future_costs
        basis = value_per_share(pair.future, future_book.bid) - value_per_share(pair.stock, stock_book.ask)
    elif direction == "reverse_cash_and_carry":
        long, short = pair.future, pair.stock
        lb, sb = future_book, stock_book
        lp, sp = terminal_future, terminal_stock
        lc, sc = future_costs, stock_costs
        basis = value_per_share(pair.future, future_book.ask) - value_per_share(pair.stock, stock_book.bid)
    else:
        raise ValueError("unknown direction")
    result = evaluate(long, short, lb, sb, exit_long_bid=lp, exit_short_ask=sp,
                      long_costs=lc, short_costs=sc,
                      other_cost_per_bundle=carry.other, carry_cost_per_bundle=carry.net,
                      now_ms=now_ms, max_age_ms=max_age_ms, max_skew_ms=max_skew_ms,
                      max_bundles=max_bundles)
    return Scenario(direction, pair.expiry_ms - now_ms, basis, settlement_future_basis, result)
