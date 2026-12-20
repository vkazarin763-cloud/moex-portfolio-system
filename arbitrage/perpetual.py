"""Research-only perpetual-future basis scenarios, not guaranteed arbitrage.

Inputs require verified instrument specifications, quantity units and signed
cash-flow estimates. No automatic funding forecast or order execution.
"""
from dataclasses import dataclass
from decimal import Decimal
from arbitrage.cash_carry import CarryCosts, native_quote, value_per_share
from arbitrage.pricing import Book, Instrument, LegCosts, Result, evaluate, positive, integer

D = Decimal


@dataclass(frozen=True)
class PerpetualScenario:
    direction: str
    holding_ms: int
    entry_basis_per_share: Decimal
    exit_basis_per_share: Decimal
    funding_receipt_per_bundle: Decimal
    result: Result


def perpetual_scenario(
    stock: Instrument, future: Instrument, stock_book: Book, future_book: Book, *,
    direction: str, holding_ms: int, exit_stock_value: Decimal,
    exit_future_basis: Decimal, funding_receipt_per_bundle: Decimal,
    stock_costs: LegCosts, future_costs: LegCosts, carry: CarryCosts,
    now_ms: int, max_age_ms: int, max_skew_ms: int, max_bundles: int,
) -> PerpetualScenario:
    """Estimate a specified close scenario, never assume forced convergence.

    exit_stock_value and exit_future_basis are currency per underlying unit,
    with basis defined as future minus spot. Exit values represent executable
    sides in a scenario, not mid-prices or guaranteed quotes.
    Funding receipt is a signed net cash amount per matched bundle for this
    direction and horizon, positive when received. CarryCosts.funding is
    financing expense, distinct from the perpetual contract funding receipt.
    Other expenses include estimated execution and adverse-basis reserves.
    """
    integer(holding_ms, "holding_ms", 1)
    positive(exit_stock_value, "exit_stock_value")
    for value in (exit_future_basis, funding_receipt_per_bundle):
        if not isinstance(value, Decimal) or not value.is_finite():
            raise ValueError("basis and funding must be finite Decimal")
    exit_s = native_quote(stock, exit_stock_value)
    exit_f = native_quote(future, exit_stock_value + exit_future_basis)
    if direction == "long_stock_short_future":
        long, short, lb, sb = stock, future, stock_book, future_book
        lp, sp, lc, sc = exit_s, exit_f, stock_costs, future_costs
        basis = value_per_share(future, future_book.bid) - value_per_share(stock, stock_book.ask)
    elif direction == "short_stock_long_future":
        long, short, lb, sb = future, stock, future_book, stock_book
        lp, sp, lc, sc = exit_f, exit_s, future_costs, stock_costs
        basis = value_per_share(future, future_book.ask) - value_per_share(stock, stock_book.bid)
    else:
        raise ValueError("unknown direction")
    result = evaluate(long, short, lb, sb, exit_long_bid=lp, exit_short_ask=sp,
                      long_costs=lc, short_costs=sc,
                      other_cost_per_bundle=carry.other,
                      carry_cost_per_bundle=carry.net - funding_receipt_per_bundle,
                      now_ms=now_ms, max_age_ms=max_age_ms,
                      max_skew_ms=max_skew_ms, max_bundles=max_bundles)
    return PerpetualScenario(direction, holding_ms, basis, exit_future_basis,
                             funding_receipt_per_bundle, result)
