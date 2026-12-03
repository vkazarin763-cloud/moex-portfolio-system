#!/usr/bin/env python3
"""Per-trade exits and risk/reward research primitives; no execution."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite, sqrt
from typing import Iterable, Sequence


@dataclass(frozen=True)
class TradeResult:
    direction: int
    entry_index: int
    entry_price: float
    stop_price: float
    target_price: float
    exit_index: int
    exit_price: float
    exit_reason: str
    gross_r_multiple: float
    net_return: float
    bars_held: int


def true_ranges(bars: Sequence[dict]) -> list[float]:
    """True range using current high/low and previous close."""
    out: list[float] = []
    previous_close = None
    for bar in bars:
        high, low, close = float(bar["high"]), float(bar["low"]), float(bar["close"])
        if not all(isfinite(x) for x in (high, low, close)) or low <= 0 or high < low:
            raise ValueError("Invalid OHLC bar")
        tr = high - low if previous_close is None else max(
            high - low, abs(high - previous_close), abs(low - previous_close)
        )
        out.append(tr)
        previous_close = close
    return out


def atr(bars: Sequence[dict], period: int = 14, end_index: int | None = None) -> float:
    """Simple rolling ATR; caller must use bars available at signal time only."""
    if isinstance(period, bool) or period < 1:
        raise ValueError("period must be a positive integer")
    end = len(bars) if end_index is None else end_index + 1
    if end < period or end > len(bars):
        raise ValueError("Insufficient bars for ATR")
    values = true_ranges(bars[:end])[-period:]
    value = sum(values) / period
    if not isfinite(value) or value <= 0:
        raise ValueError("ATR must be positive and finite")
    return value


def make_levels(entry_price: float, direction: int, atr_value: float,
                stop_atr: float = 2.0, reward_risk: float = 2.0) -> tuple[float, float]:
    """Create directional stop/target. direction: +1 LONG, -1 SHORT."""
    if direction not in (-1, 1):
        raise ValueError("direction must be +1 or -1")
    if not all(isfinite(x) and x > 0 for x in (entry_price, atr_value, stop_atr, reward_risk)):
        raise ValueError("prices and multipliers must be positive and finite")
    risk = stop_atr * atr_value
    stop = entry_price - direction * risk
    target = entry_price + direction * risk * reward_risk
    if stop <= 0:
        raise ValueError("Stop price must be positive")
    return stop, target


def simulate_trade(bars: Sequence[dict], entry_index: int, direction: int,
                   stop_price: float, target_price: float, max_bars: int = 20,
                   cost_bps_per_side: float = 5.0,
                   trailing_atr: float | None = None,
                   atr_period: int = 14) -> TradeResult:
    """Enter at the signal bar close; exits become active on the following bar.

    If both stop and target are touched in one daily bar, assume the stop was hit
    first. Stop gaps fill at the worse opening price. Target gaps fill at target.
    """
    if direction not in (-1, 1):
        raise ValueError("direction must be +1 or -1")
    if not 0 <= entry_index < len(bars) - 1:
        raise ValueError("Entry requires at least one following bar")
    if isinstance(max_bars, bool) or max_bars < 1:
        raise ValueError("max_bars must be a positive integer")
    if cost_bps_per_side < 0 or not isfinite(cost_bps_per_side):
        raise ValueError("cost_bps_per_side must be non-negative")
    entry = float(bars[entry_index]["close"])
    stop, target = float(stop_price), float(target_price)
    initial_risk = direction * (entry - stop)
    reward = direction * (target - entry)
    if entry <= 0 or initial_risk <= 0 or reward <= 0:
        raise ValueError("Stop/target are on the wrong side of entry")
    highest = entry
    lowest = entry
    last_index = min(len(bars) - 1, entry_index + max_bars)
    exit_index, exit_price, reason = last_index, float(bars[last_index]["close"]), "time_exit"

    for i in range(entry_index + 1, last_index + 1):
        bar = bars[i]
        o, h, l, c = (float(bar[k]) for k in ("open", "high", "low", "close"))
        if not all(isfinite(x) for x in (o, h, l, c)) or l <= 0 or h < l:
            raise ValueError("Invalid OHLC bar")
        stop_hit = l <= stop if direction == 1 else h >= stop
        target_hit = h >= target if direction == 1 else l <= target
        if stop_hit and target_hit:
            exit_index, exit_price, reason = i, stop, "stop_and_target_same_bar_stop_first"
            break
        if stop_hit:
            exit_index = i
            exit_price = min(o, stop) if direction == 1 else max(o, stop)
            reason = "stop_gap" if (o < stop if direction == 1 else o > stop) else "stop"
            break
        if target_hit:
            exit_index, exit_price, reason = i, target, "take_profit"
            break
        highest, lowest = max(highest, h), min(lowest, l)
        if trailing_atr is not None:
            current_atr = atr(bars[:i + 1], atr_period)
            if trailing_atr <= 0 or not isfinite(trailing_atr):
                raise ValueError("trailing_atr must be positive")
            if direction == 1:
                stop = max(stop, highest - trailing_atr * current_atr)
            else:
                stop = min(stop, lowest + trailing_atr * current_atr)

    gross = direction * (exit_price - entry) / initial_risk
    # Round-trip cost as a fraction of entry notional, expressed in initial-risk units.
    costs = 2.0 * cost_bps_per_side / 10000.0 * entry / initial_risk
    net = direction * (exit_price - entry) / entry - 2.0 * cost_bps_per_side / 10000.0
    return TradeResult(direction, entry_index, entry, stop_price, target_price,
                       exit_index, exit_price, reason, gross, net,
                       exit_index - entry_index)


def estimate_win_probability(prior_outcomes: Iterable[bool], min_samples: int = 30) -> dict:
    """Estimate TP-before-SL probability using only already completed prior trades."""
    outcomes = list(prior_outcomes)
    wins = sum(bool(x) for x in outcomes)
    n = len(outcomes)
    # Beta(1,1) posterior mean; Wilson lower bound is a conservative diagnostic.
    p = (wins + 1.0) / (n + 2.0)
    z = 1.96
    denom = 1.0 + z*z/n if n else 1.0
    centre = p if n else 0.5
    wilson_lower = ((centre + z*z/(2*n) - z*sqrt((centre*(1-centre)+z*z/(4*n))/n)) / denom
                    if n else 0.0)
    return {
        "samples": n, "wins": wins, "probability": round(p, 6),
        "wilson_95_lower": round(max(0.0, wilson_lower), 6),
        "status": "ESTIMABLE" if n >= min_samples else "INSUFFICIENT_HISTORY",
    }


def expected_value_r(probability: float, reward_r: float, risk_r: float = 1.0,
                     round_trip_cost_r: float = 0.0) -> float:
    """Expected net R using an independently estimated TP-before-SL probability."""
    if not 0 <= probability <= 1 or reward_r <= 0 or risk_r <= 0 or round_trip_cost_r < 0:
        raise ValueError("Invalid probability, reward/risk, or costs")
    return probability * reward_r - (1.0 - probability) * risk_r - round_trip_cost_r
