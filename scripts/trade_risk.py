"""Per-trade stop/target and risk/reward research primitives.

Research and paper simulation only. No broker integration or order execution.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Iterable, Literal

Side = Literal["LONG", "SHORT"]

@dataclass(frozen=True)
class TradePlan:
    side: Side
    entry: float
    stop: float
    target: float
    risk_per_unit: float
    reward_per_unit: float
    risk_reward: float

@dataclass(frozen=True)
class ExitResult:
    exit_price: float
    exit_reason: str
    gross_pnl_per_unit: float
    net_pnl_per_unit: float
    net_return_pct: float
    realized_r: float


def make_trade_plan(side: Side, entry: float, atr: float,
                    stop_atr: float = 2.0, reward_multiple: float = 2.0) -> TradePlan:
    """Build volatility-scaled levels using ATR known before entry."""
    if side not in ("LONG", "SHORT"):
        raise ValueError("side must be LONG or SHORT")
    if min(entry, atr, stop_atr, reward_multiple) <= 0:
        raise ValueError("entry, atr, stop_atr and reward_multiple must be positive")
    distance = atr * stop_atr
    stop, target = ((entry-distance, entry+distance*reward_multiple) if side == "LONG"
                    else (entry+distance, entry-distance*reward_multiple))
    if min(stop, target) <= 0:
        raise ValueError("calculated stop and target must be positive")
    risk, reward = abs(entry-stop), abs(target-entry)
    return TradePlan(side, entry, stop, target, risk, reward, reward/risk)


def calculate_atr(bars: Iterable[dict], period: int = 14) -> float:
    """Simple ATR from the last completed bars; caller excludes the entry bar."""
    rows = list(bars)
    if period < 1 or len(rows) < period + 1:
        raise ValueError("need period+1 completed OHLC bars to calculate ATR")
    ranges = []
    for prev, cur in zip(rows[-period-1:-1], rows[-period:]):
        high, low, prev_close = float(cur["high"]), float(cur["low"]), float(prev["close"])
        if min(high, low, prev_close) <= 0 or high < low:
            raise ValueError("invalid OHLC values")
        ranges.append(max(high-low, abs(high-prev_close), abs(low-prev_close)))
    return sum(ranges)/len(ranges)


def size_by_risk(entry: float, stop: float, risk_budget: float) -> dict:
    """Hypothetical units from a supplied risk budget; no portfolio capital assumed."""
    if min(entry, stop, risk_budget) <= 0 or entry == stop:
        raise ValueError("positive entry, stop, risk budget and nonzero stop distance required")
    distance = abs(entry-stop)
    units = risk_budget/distance
    return {"risk_budget": risk_budget, "risk_per_unit": distance, "units": units,
            "notional": units*entry, "planned_loss_at_stop": units*distance}


def resolve_exit(plan: TradePlan, bar: dict,
                 round_trip_cost_bps: float = 10.0) -> ExitResult | None:
    """Resolve OHLC conservatively: stop first if both levels touched; stop gaps fill worse."""
    if round_trip_cost_bps < 0:
        raise ValueError("round_trip_cost_bps cannot be negative")
    o, h, l = (float(bar[k]) for k in ("open", "high", "low"))
    if min(o, h, l) <= 0 or h < max(o, l) or l > min(o, h):
        raise ValueError("invalid OHLC bar")
    if plan.side == "LONG":
        stop_hit, target_hit = l <= plan.stop, h >= plan.target
        if stop_hit:
            price, reason = (min(o, plan.stop) if o <= plan.stop else plan.stop), "STOP_LOSS"
        elif target_hit:
            price, reason = plan.target, "TAKE_PROFIT"
        else:
            return None
        gross = price-plan.entry
    else:
        stop_hit, target_hit = h >= plan.stop, l <= plan.target
        if stop_hit:
            price, reason = (max(o, plan.stop) if o >= plan.stop else plan.stop), "STOP_LOSS"
        elif target_hit:
            price, reason = plan.target, "TAKE_PROFIT"
        else:
            return None
        gross = plan.entry-price
    costs = (plan.entry+price)*round_trip_cost_bps/10000.0
    net = gross-costs
    return ExitResult(price, reason, gross, net, net/plan.entry*100, net/plan.risk_per_unit)


def evaluate_trade_outcome(plan: TradePlan, bars_after_entry: Iterable[dict],
                           round_trip_cost_bps: float = 10.0) -> ExitResult:
    """Walk forward; if neither level hits, close at the final bar."""
    rows = list(bars_after_entry)
    if not rows:
        raise ValueError("at least one post-entry bar is required")
    for bar in rows:
        result = resolve_exit(plan, bar, round_trip_cost_bps)
        if result is not None:
            return result
    close = float(rows[-1]["close"])
    if close <= 0:
        raise ValueError("final close must be positive")
    gross = close-plan.entry if plan.side == "LONG" else plan.entry-close
    net = gross-(plan.entry+close)*round_trip_cost_bps/10000.0
    return ExitResult(close, "TIME_EXIT", gross, net, net/plan.entry*100, net/plan.risk_per_unit)
