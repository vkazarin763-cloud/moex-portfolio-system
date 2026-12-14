from __future__ import annotations

from typing import Any


def calculate_signal_quality_score(candidate: dict[str, Any], review: dict[str, Any]) -> dict[str, Any]:
    """Informational 0-100 setup-quality score; never an approval gate."""
    technical = candidate.get("technical_confirmation") or {}
    liquidity = technical.get("liquidity_metrics") or {}
    plan = candidate.get("trade_plan") or {}
    context = candidate.get("market_context") or {}
    h1 = 12.5 if technical.get("h1_confirmed") is True else 0.0
    d1 = 12.5 if technical.get("trend_confirmed") is True else 0.0
    try:
        spread_points = max(0.0, min(10.0, 10.0 * (1.0 - float(liquidity["spread_pct"]) / 0.50)))
    except (KeyError, TypeError, ValueError):
        spread_points = 0.0
    try:
        activity_points = max(0.0, min(10.0, float(liquidity["active_h1_ratio"]) * 10.0))
    except (KeyError, TypeError, ValueError):
        activity_points = 0.0
    try:
        freshness = max(0.0, min(8.0, 8.0 * (1.0 - float(plan["quote_age_seconds"]) / 900.0)))
    except (KeyError, TypeError, ValueError):
        freshness = 0.0
    rr_points = 0.0
    cost_analysis = plan.get("cost_analysis") or {}
    net_rr = cost_analysis.get("net_reward_risk") or []
    if cost_analysis.get("available") is True and cost_analysis.get("tp1_net_positive") is True:
        for index, threshold in enumerate((1.0, 1.5, 2.0)):
            try:
                rr_points += 4.0 * max(0.0, min(1.0, float(net_rr[index]) / threshold))
            except (IndexError, TypeError, ValueError):
                continue
    support = max(0, min(2, int(review.get("analyst_support_count") or 0)))
    agent_points = 10.0 * support
    context_points = 15.0 if context.get("reliable") is True and context.get("aligned") is True else 0.0
    components = {
        "technical_h1": round(h1, 1), "technical_d1": round(d1, 1),
        "liquidity_spread": round(spread_points, 1),
        "liquidity_h1_activity": round(activity_points, 1),
        "trade_plan_quote_freshness": round(freshness, 1),
        "trade_plan_net_reward_risk_after_costs": round(rr_points, 1),
        "agent_directional_support": round(agent_points, 1),
        "market_context_alignment": round(context_points, 1),
    }
    return {
        "score": max(0, min(100, round(sum(components.values())))),
        "version": "quality-v1",
        "components": components,
        "meaning": "Informational setup-quality score; not win probability and not an approval threshold.",
    }
