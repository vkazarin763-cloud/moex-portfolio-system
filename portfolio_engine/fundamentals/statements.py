"""Point-in-time normalized issuer financial statements.

Source-specific crawlers must populate this model only after capturing the
issuer's original publication timestamp and immutable source snapshot.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Mapping


@dataclass(frozen=True)
class FinancialStatement:
    issuer_id: str
    instrument: str
    statement_type: str
    period_start: datetime
    period_end: datetime
    published_at: datetime
    retrieved_at: datetime
    currency: str
    unit: str
    metrics: Mapping[str, Decimal]
    source_url: str
    source_hash: str
    revision: int = 1

    def __post_init__(self) -> None:
        if not self.issuer_id or not self.instrument or not self.source_url or not self.source_hash:
            raise ValueError("issuer, instrument and immutable source reference are required")
        if self.statement_type not in {"IFRS", "RAS", "unknown"}:
            raise ValueError("statement_type must be IFRS, RAS or unknown")
        for value in (self.period_start, self.period_end, self.published_at, self.retrieved_at):
            if value.tzinfo is None:
                raise ValueError("all statement timestamps must be timezone-aware")
        if self.period_start >= self.period_end:
            raise ValueError("financial period must have positive duration")
        if self.published_at > self.retrieved_at:
            raise ValueError("retrieval cannot precede original publication")
        if self.revision < 1:
            raise ValueError("revision must be positive")
        if not self.currency or not self.unit:
            raise ValueError("currency and measurement unit are required")
        if any(not isinstance(v, Decimal) for v in self.metrics.values()):
            raise ValueError("financial metric values must be Decimal")

    def eligible_at(self, decision_at: datetime) -> bool:
        if decision_at.tzinfo is None:
            return False
        return self.published_at <= decision_at and self.retrieved_at <= decision_at
