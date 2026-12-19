"""Conservative, deterministic target construction for research/shadow mode."""
from __future__ import annotations
from decimal import Decimal
from datetime import datetime
from .models import Assessment, Direction, PortfolioTarget, TargetPosition


def construct_target(assessments: list[Assessment], decision_at: datetime,
                     max_positions: int = 20, max_single_weight: Decimal = Decimal("0.10"),
                     cash_floor: Decimal = Decimal("0.05")) -> PortfolioTarget:
    if max_positions < 1 or not Decimal("0") <= cash_floor <= Decimal("1"):
        raise ValueError("Invalid portfolio constraints")
    eligible = [a for a in assessments if a.eligible(decision_at)]
    # Keep the strongest thesis per instrument and reject ambiguous same-name directions.
    by_symbol: dict[str, list[Assessment]] = {}
    for item in eligible:
        by_symbol.setdefault(item.instrument, []).append(item)
    selected = []
    for symbol, candidates in by_symbol.items():
        directions = {x.direction for x in candidates}
        if len(directions) != 1:
            continue
        selected.append(max(candidates, key=lambda x: (x.score, x.confidence, x.data_quality)))
    selected.sort(key=lambda x: (x.score, x.confidence, x.data_quality), reverse=True)
    selected = selected[:max_positions]
    if not selected:
        return PortfolioTarget((), Decimal("1"), decision_at, "No assessments passed evidence and quality gates; remain in cash.")
    investable = Decimal("1") - cash_floor
    raw = [max(Decimal("0"), a.score) for a in selected]
    denominator = sum(raw, Decimal("0"))
    if denominator == 0:
        return PortfolioTarget((), Decimal("1"), decision_at, "Eligible scores were zero; remain in cash.")
    weights = [min(max_single_weight, investable * score / denominator) for score in raw]
    used = sum(weights, Decimal("0"))
    positions = tuple(TargetPosition(a.instrument, a.direction, w) for a, w in zip(selected, weights) if w > 0)
    return PortfolioTarget(positions, Decimal("1") - used, decision_at,
                           "Weights are score-proportional, capped per name; residual remains cash.")
