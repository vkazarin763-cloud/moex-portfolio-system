"""Online matched-exposure spread research; no orders or profit guarantees.

Only previously observed, synchronized quotes enter the reference window.
A z-score is an anomaly measure, not proof of stationarity or convergence.
The caller supplies normalized, verified units and conservative cost estimates.
"""
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
from math import lcm
from arbitrage.cash_carry import value_per_share
from arbitrage.pricing import Book, Instrument, integer, nonnegative, positive

D = Decimal


@dataclass(frozen=True)
class Observation:
    timestamp_ms: int
    mid_spread: Decimal
    prior_mean: Decimal | None
    prior_std: Decimal | None
    zscore: Decimal | None
    candidate: str | None
    net_scenario_per_bundle: Decimal | None
    reason: str


class OnlineSpread:
    def __init__(self, left: Instrument, right: Instrument, *,
                 window: int, min_samples: int, sample_interval_ms: int,
                 max_gap_ms: int, max_age_ms: int, max_skew_ms: int,
                 entry_z: Decimal, min_std: Decimal, min_net_cash: Decimal):
        if left.symbol == right.symbol or left.currency != right.currency:
            raise ValueError("distinct same-currency instruments required")
        for value, name, minimum in (
            (window, "window", 2), (min_samples, "min_samples", 2),
            (sample_interval_ms, "sample_interval_ms", 1),
            (max_gap_ms, "max_gap_ms", 1), (max_age_ms, "max_age_ms", 0),
            (max_skew_ms, "max_skew_ms", 0)):
            integer(value, name, minimum)
        if min_samples > window or max_gap_ms < sample_interval_ms:
            raise ValueError("invalid window configuration")
        positive(entry_z, "entry_z")
        positive(min_std, "min_std")
        nonnegative(min_net_cash, "min_net_cash")
        self.left, self.right = left, right
        self.window = deque(maxlen=window)
        self.min_samples = min_samples
        self.interval = sample_interval_ms
        self.max_gap = max_gap_ms
        self.max_age = max_age_ms
        self.max_skew = max_skew_ms
        self.entry_z, self.min_std, self.min_net = entry_z, min_std, min_net_cash
        self.bundle = lcm(left.hedge_units_per_lot, right.hedge_units_per_lot)
        self.last_sample_ms = None

    def clear(self):
        self.window.clear()
        self.last_sample_ms = None

    def observe(self, left_book: Book, right_book: Book, *, now_ms: int,
                narrowing_cost: Decimal, widening_cost: Decimal):
        """Return None between sampling intervals; otherwise one observation.

        Costs are signed? No: both inputs are nonnegative conservative cash
        expenses per bundle, including entry/exit fees, exit bid/ask friction,
        financing, funding/borrow/dividends as applicable and slippage reserve.
        A return to the historical mid mean is only an assumed exit scenario.
        """
        integer(now_ms, "now_ms", 1)
        nonnegative(narrowing_cost, "narrowing_cost")
        nonnegative(widening_cost, "widening_cost")
        if (left_book.symbol != self.left.symbol or right_book.symbol != self.right.symbol
                or any(not 0 <= now_ms - b.timestamp_ms <= self.max_age
                       for b in (left_book, right_book))
                or abs(left_book.timestamp_ms - right_book.timestamp_ms) > self.max_skew
                or left_book.bid >= left_book.ask or right_book.bid >= right_book.ask):
            self.clear()
            raise ValueError("invalid, stale or unsynchronized quotes")
        if self.last_sample_ms is not None:
            elapsed = now_ms - self.last_sample_ms
            if elapsed < 0:
                self.clear()
                raise ValueError("nonmonotonic sample clock")
            if elapsed > self.max_gap:
                self.clear()
            elif elapsed < self.interval:
                return None
        l_bid = value_per_share(self.left, left_book.bid)
        l_ask = value_per_share(self.left, left_book.ask)
        r_bid = value_per_share(self.right, right_book.bid)
        r_ask = value_per_share(self.right, right_book.ask)
        spread = (r_bid + r_ask - l_bid - l_ask) / 2
        mean = std = z = net = candidate = None
        reason = "warmup"
        if len(self.window) >= self.min_samples:
            mean = sum(self.window, D("0")) / len(self.window)
            variance = sum((x-mean)**2 for x in self.window) / (len(self.window)-1)
            std = variance.sqrt()
            reason = "low_variance"
            if std >= self.min_std:
                z = (spread-mean)/std
                reason = "inside_threshold"
                if z >= self.entry_z or z <= -self.entry_z:
                    narrow = z >= self.entry_z
                    if narrow:
                        enough = (left_book.ask_lots >= self.bundle // self.left.hedge_units_per_lot
                                  and right_book.bid_lots >= self.bundle // self.right.hedge_units_per_lot)
                        net = (r_bid-l_ask-mean)*self.bundle - narrowing_cost
                        direction = "long_left_short_right"
                    else:
                        enough = (left_book.bid_lots >= self.bundle // self.left.hedge_units_per_lot
                                  and right_book.ask_lots >= self.bundle // self.right.hedge_units_per_lot)
                        net = (mean-r_ask+l_bid)*self.bundle - widening_cost
                        direction = "short_left_long_right"
                    reason = "insufficient_liquidity" if not enough else "insufficient_net"
                    if enough and net > self.min_net:
                        candidate, reason = direction, "scenario_candidate"
        self.window.append(spread)
        self.last_sample_ms = now_ms
        return Observation(now_ms, spread, mean, std, z, candidate, net, reason)
