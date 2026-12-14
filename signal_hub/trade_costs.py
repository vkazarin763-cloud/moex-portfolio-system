from __future__ import annotations

import math
from typing import Any


def estimate_round_trip_costs(
    instrument: str,
    direction: str,
    entry: float,
    stop: float,
    targets: list[float],
    bid: float,
    ask: float,
) -> dict[str, Any]:
    """Estimate conservative price-unit costs using the user's Finam sell-side tariff.

    The estimate includes one full quoted spread and the sell-side commission.
    Futures multipliers cancel in price-relative ratios, but are still required
    separately for currency P/L accounting.
    """
    symbol = str(instrument or "").upper()
    mic = symbol.rpartition("@")[2]
    if mic == "MISX":
        kind, fee_rate = "stock", 0.0028
    elif mic in {"RTSX", "RUSX", "FORTS"}:
        kind, fee_rate = "future", 0.0008
    else:
        return {"available": False, "reason": "unsupported_instrument_type_for_cost_model"}

    side = str(direction or "").upper()
    if side not in {"LONG", "SHORT"}:
        return {"available": False, "reason": "invalid_direction_for_cost_model"}
    values = [entry, stop, bid, ask, *targets]
    if not all(math.isfinite(float(value)) and float(value) > 0 for value in values):
        return {"available": False, "reason": "invalid_price_for_cost_model"}
    if bid > ask:
        return {"available": False, "reason": "crossed_quote_for_cost_model"}

    spread_cost = ask - bid
    # Finam charges only the sell leg: entry for SHORT, exit for LONG.
    sell_leg_prices = [entry] + ([stop] + targets if side == "LONG" else [])
    commission_for_stop = (stop if side == "LONG" else entry) * fee_rate
    round_trip_cost_to_stop = spread_cost + commission_for_stop
    net_risk = abs(entry - stop) + round_trip_cost_to_stop
    net_rewards = []
    net_reward_risk = []
    for target in targets:
        commission = (target if side == "LONG" else entry) * fee_rate
        net_reward = abs(target - entry) - spread_cost - commission
        net_rewards.append(net_reward)
        net_reward_risk.append(net_reward / net_risk if net_risk > 0 else None)

    return {
        "available": True,
        "instrument_type": kind,
        "currency_cost_requires_contract_multiplier": kind == "future",
        "commission_rate_sell_side": fee_rate,
        "spread_cost_per_unit": round(spread_cost, 10),
        "commission_to_stop_per_unit": round(commission_for_stop, 10),
        "estimated_round_trip_cost_to_stop_per_unit": round(round_trip_cost_to_stop, 10),
        "net_risk_per_unit": round(net_risk, 10),
        "estimated_net_rewards_per_unit": [round(value, 10) for value in net_rewards],
        "net_reward_risk": [round(value, 4) for value in net_reward_risk],
        "tp1_net_positive": bool(net_rewards and net_rewards[0] > 0),
        "tp2_net_reward_risk": round(net_reward_risk[1], 4) if len(net_reward_risk) > 1 else None,
        "cost_model": "Finam sell-side commission + one full quoted spread; estimate, excludes slippage",
    }
