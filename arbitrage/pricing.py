"""Read-only, two-leg linear spread scenario evaluator. No broker calls.

All monetary values are in the same currency. Prices and multipliers must
be normalized from instrument specifications by the market-data adapter.
An exit scenario is an assumption, not a forecast or guaranteed payoff.
"""
from dataclasses import dataclass
from decimal import Decimal
from math import lcm

D = Decimal
ZERO = D("0")


def positive(value: Decimal, name: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise ValueError(f"{name} must be a positive finite Decimal")


def nonnegative(value: Decimal, name: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ValueError(f"{name} must be a nonnegative finite Decimal")


def integer(value: int, name: str, minimum: int = 0) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


@dataclass(frozen=True)
class Instrument:
    symbol: str
    currency: str
    # Common integer hedge units represented by one broker order lot.
    # Choose a common scaling unit for fractional underlying amounts.
    hedge_units_per_lot: int
    # Cash P&L for one price point per broker order lot.
    pnl_multiplier: Decimal
    # Explicit turnover basis per price point per lot, for rate-based fees.
    turnover_multiplier: Decimal

    def __post_init__(self):
        if not self.symbol or not self.currency:
            raise ValueError("symbol and currency required")
        integer(self.hedge_units_per_lot, "hedge_units_per_lot", 1)
        positive(self.pnl_multiplier, "pnl_multiplier")
        positive(self.turnover_multiplier, "turnover_multiplier")


@dataclass(frozen=True)
class Book:
    symbol: str
    bid: Decimal
    ask: Decimal
    bid_lots: int
    ask_lots: int
    # Exchange/source timestamp in Unix milliseconds, not reception time.
    timestamp_ms: int

    def __post_init__(self):
        positive(self.bid, "bid")
        positive(self.ask, "ask")
        if self.bid > self.ask:
            raise ValueError("crossed book")
        integer(self.bid_lots, "bid_lots")
        integer(self.ask_lots, "ask_lots")
        integer(self.timestamp_ms, "timestamp_ms", 1)


@dataclass(frozen=True)
class Fee:
    # Decimal rate: 0.001 = 0.1%; fixed cash fee per order lot.
    # Include brokerage and exchange charges or use a conservative bound.
    rate: Decimal
    fixed_per_lot: Decimal

    def __post_init__(self):
        nonnegative(self.rate, "rate")
        nonnegative(self.fixed_per_lot, "fixed_per_lot")

    def cash(self, instrument: Instrument, price: Decimal, lots: int) -> Decimal:
        return lots * (self.fixed_per_lot +
                       price * instrument.turnover_multiplier * self.rate)


@dataclass(frozen=True)
class LegCosts:
    entry: Fee
    exit: Fee


@dataclass(frozen=True)
class Result:
    long_lots: int
    short_lots: int
    hedge_units: int
    entry_long_ask: Decimal
    entry_short_bid: Decimal
    gross_cash: Decimal
    fee_cash: Decimal
    other_cost_cash: Decimal
    carry_cash: Decimal
    net_cash: Decimal
    entry_turnover_cash: Decimal


def evaluate(
    long: Instrument, short: Instrument, long_book: Book, short_book: Book,
    *, exit_long_bid: Decimal, exit_short_ask: Decimal,
    long_costs: LegCosts, short_costs: LegCosts,
    other_cost_per_bundle: Decimal, carry_cost_per_bundle: Decimal,
    now_ms: int, max_age_ms: int, max_skew_ms: int, max_bundles: int,
) -> Result:
    """Evaluate an explicitly specified exit for a matched long/short spread.

    Uses executable-side top-of-book entry prices and displayed size.
    Sizes are capped by max_bundles (not a margin or cash availability check).
    Positive carry is a cost; negative carry is a modeled receipt.
    Other cost is an additional conservative slippage/fee reserve.
    No exit liquidity, execution, funding or payoff is guaranteed.
    """
    if long.symbol == short.symbol or long.currency != short.currency:
        raise ValueError("distinct instruments with matching currency required")
    if long.symbol != long_book.symbol or short.symbol != short_book.symbol:
        raise ValueError("instrument/book mismatch")
    for value, name in [(now_ms, "now_ms"), (max_age_ms, "max_age_ms"),
                        (max_skew_ms, "max_skew_ms"), (max_bundles, "max_bundles")]:
        integer(value, name, 1 if name in ("now_ms", "max_bundles") else 0)
    for book in (long_book, short_book):
        age = now_ms - book.timestamp_ms
        if age < 0 or age > max_age_ms:
            raise ValueError("stale or future-dated book")
    if abs(long_book.timestamp_ms - short_book.timestamp_ms) > max_skew_ms:
        raise ValueError("book timestamp skew exceeds limit")
    positive(exit_long_bid, "exit_long_bid")
    positive(exit_short_ask, "exit_short_ask")
    nonnegative(other_cost_per_bundle, "other_cost_per_bundle")
    if not isinstance(carry_cost_per_bundle, Decimal) or not carry_cost_per_bundle.is_finite():
        raise ValueError("carry cost must be a finite Decimal")

    common_units = lcm(long.hedge_units_per_lot, short.hedge_units_per_lot)
    long_per_bundle = common_units // long.hedge_units_per_lot
    short_per_bundle = common_units // short.hedge_units_per_lot
    bundles = min(max_bundles, long_book.ask_lots // long_per_bundle,
                  short_book.bid_lots // short_per_bundle)
    if bundles < 1:
        raise ValueError("insufficient top-of-book liquidity for a matched bundle")
    nl, ns = bundles * long_per_bundle, bundles * short_per_bundle

    entry_l, entry_s = long_book.ask, short_book.bid
    gross = (nl * long.pnl_multiplier * (exit_long_bid - entry_l) +
             ns * short.pnl_multiplier * (entry_s - exit_short_ask))
    fees = (long_costs.entry.cash(long, entry_l, nl) +
            long_costs.exit.cash(long, exit_long_bid, nl) +
            short_costs.entry.cash(short, entry_s, ns) +
            short_costs.exit.cash(short, exit_short_ask, ns))
    other = bundles * other_cost_per_bundle
    carry = bundles * carry_cost_per_bundle
    turnover = (nl * entry_l * long.turnover_multiplier +
                ns * entry_s * short.turnover_multiplier)
    return Result(nl, ns, bundles * common_units, entry_l, entry_s,
                  gross, fees, other, carry, gross - fees - other - carry,
                  turnover)
