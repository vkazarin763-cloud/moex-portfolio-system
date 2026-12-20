"""Explicit cost components for a two-sided round trip.

Rates are decimal fractions of the instrument's verified turnover basis.
No default tariff: zero fees must be explicitly specified. A model is not
evidence of a broker tariff; caller must separately establish verification.
"""
from dataclasses import dataclass
from arbitrage.pricing import Fee, LegCosts


@dataclass(frozen=True)
class SideCharges:
    broker: Fee
    exchange: Fee
    clearing: Fee

    def __post_init__(self):
        if not all(isinstance(x, Fee) for x in (self.broker, self.exchange, self.clearing)):
            raise ValueError("all fee components required")

    def total(self):
        parts = (self.broker, self.exchange, self.clearing)
        return Fee(sum(x.rate for x in parts), sum(x.fixed_per_lot for x in parts))


@dataclass(frozen=True)
class Tariff:
    buy: SideCharges
    sell: SideCharges

    def __post_init__(self):
        if not isinstance(self.buy, SideCharges) or not isinstance(self.sell, SideCharges):
            raise ValueError("both sides required")

    def round_trip(self, direction):
        if direction == "long":
            return LegCosts(self.buy.total(), self.sell.total())
        if direction == "short":
            return LegCosts(self.sell.total(), self.buy.total())
        raise ValueError("unknown direction")
