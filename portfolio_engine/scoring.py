"""Deterministic baseline scoring; model outputs remain separate from probability."""
from decimal import Decimal
from .models import Assessment, Direction

LONG_WEIGHTS = {
    "financial_quality": Decimal("0.25"),
    "growth": Decimal("0.20"),
    "valuation": Decimal("0.15"),
    "financial_stability": Decimal("0.15"),
    "news_catalysts": Decimal("0.15"),
    "industry": Decimal("0.10"),
}
SHORT_WEIGHTS = {
    "financial_deterioration": Decimal("0.25"),
    "overvaluation": Decimal("0.15"),
    "growth_deterioration": Decimal("0.20"),
    "debt_corporate_risks": Decimal("0.15"),
    "negative_events": Decimal("0.15"),
    "relative_weakness": Decimal("0.10"),
}


def weighted_score(direction: Direction, factors: dict[str, Decimal]) -> Decimal:
    weights = LONG_WEIGHTS if direction == Direction.LONG else SHORT_WEIGHTS
    if set(factors) != set(weights):
        missing, extra = set(weights) - set(factors), set(factors) - set(weights)
        raise ValueError(f"Factor mismatch; missing={sorted(missing)}, extra={sorted(extra)}")
    if any(not Decimal("0") <= value <= Decimal("100") for value in factors.values()):
        raise ValueError("Factor scores must be between 0 and 100")
    return sum((factors[key] * weight for key, weight in weights.items()), Decimal("0"))


def build_assessment(instrument: str, direction: Direction, factors: dict[str, Decimal],
                     confidence: Decimal, data_quality: Decimal, thesis: str, evidence=()) -> Assessment:
    return Assessment(instrument, direction, weighted_score(direction, factors),
                      confidence, data_quality, thesis, tuple(evidence))
