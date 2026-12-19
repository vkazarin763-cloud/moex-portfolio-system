"""Typed domain models for the fundamental portfolio engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Optional


class Direction(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    CASH = "CASH"


@dataclass(frozen=True)
class Evidence:
    source: str
    published_at: datetime
    retrieved_at: datetime
    reference: str
    content_hash: str

    def is_point_in_time_valid(self, decision_at: datetime) -> bool:
        return (self.published_at.tzinfo is not None
                and self.retrieved_at.tzinfo is not None
                and decision_at.tzinfo is not None
                and self.published_at <= decision_at
                and self.retrieved_at <= decision_at
                and bool(self.source and self.reference and self.content_hash))


@dataclass(frozen=True)
class Assessment:
    instrument: str
    direction: Direction
    score: Decimal
    confidence: Decimal
    data_quality: Decimal
    thesis: str
    evidence: tuple[Evidence, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        for name in ("score", "confidence", "data_quality"):
            value = getattr(self, name)
            if not Decimal("0") <= value <= Decimal("100"):
                raise ValueError(f"{name} must be between 0 and 100")
        if self.direction == Direction.CASH:
            raise ValueError("Cash is a portfolio allocation, not an instrument assessment")
        if not self.instrument.strip() or not self.thesis.strip():
            raise ValueError("instrument and thesis are required")

    def eligible(self, decision_at: datetime, min_confidence: Decimal = Decimal("60"),
                 min_data_quality: Decimal = Decimal("70")) -> bool:
        if self.confidence < min_confidence or self.data_quality < min_data_quality:
            return False
        if not self.evidence or not all(e.is_point_in_time_valid(decision_at) for e in self.evidence):
            return False
        # Short ideas require an explicit deterioration thesis, not valuation alone.
        if self.direction == Direction.SHORT and not any(
            token in self.thesis.lower() for token in
            ("deteriorat", "declin", "debt", "liquidity", "fraud", "loss", "downward", "negative")
        ):
            return False
        return True


@dataclass(frozen=True)
class TargetPosition:
    instrument: str
    direction: Direction
    weight: Decimal
    lots: int = 0

    def __post_init__(self) -> None:
        if self.direction == Direction.CASH or self.weight < 0 or self.weight > 1:
            raise ValueError("Invalid target position")
        if self.lots < 0:
            raise ValueError("lots cannot be negative")


@dataclass(frozen=True)
class PortfolioTarget:
    positions: tuple[TargetPosition, ...]
    cash_weight: Decimal
    decision_at: datetime
    rationale: str

    def __post_init__(self) -> None:
        if not Decimal("0") <= self.cash_weight <= Decimal("1"):
            raise ValueError("cash_weight must be between 0 and 1")
        total = self.cash_weight + sum((p.weight for p in self.positions), Decimal("0"))
        if total > Decimal("1.0000001"):
            raise ValueError("Portfolio weights cannot exceed 100%")
        if len({p.instrument for p in self.positions}) != len(self.positions):
            raise ValueError("Duplicate instruments in portfolio target")
        if self.decision_at.tzinfo is None:
            raise ValueError("decision_at must be timezone-aware")
