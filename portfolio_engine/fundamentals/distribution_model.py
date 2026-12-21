"""Shared research-only cash-distribution valuation primitives.

Inputs are explicit scenario assumptions, never inferred from market prices.
The caller owns evidence, accounting scope, share eligibility and scenario selection.
"""
from decimal import Decimal as D

def number(value):
    x = D(str(value))
    if not x.is_finite():
        raise ValueError("Nonfinite scenario input")
    return x

def distribution_pv(distributions, discount_rate, terminal_growth=None):
    """End-of-year PV, in the same currency/unit as distributions.

    None means finite horizon with zero terminal value. A terminal growth
    assumption is applied only to the last positive scenario distribution.
    Returns explicit period PV and terminal PV separately.
    """
    cash = tuple(number(v) for v in distributions)
    rate = number(discount_rate)
    if not cash or not 0 < rate < 1 or any(v < 0 for v in cash):
        raise ValueError("Invalid cash distribution scenario")
    finite = sum((v / (1 + rate) ** i for i, v in enumerate(cash, 1)), D(0))
    terminal = D(0)
    if terminal_growth is not None:
        g = number(terminal_growth)
        if not 0 <= g < rate or cash[-1] <= 0:
            raise ValueError("Invalid terminal distribution")
        terminal = cash[-1] * (1 + g) / (rate - g) / (1 + rate) ** len(cash)
    return finite, terminal
