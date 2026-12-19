"""Point-in-time normalized issuer financial statements.

Source-specific crawlers must populate this model only after capturing the
issuer's original publication timestamp and immutable source snapshot.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Mapping
from urllib.parse import urlparse
import re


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
    retrieval_url: str | None = None

    def __post_init__(self) -> None:
        if not self.issuer_id.strip() or not self.instrument.strip():
            raise ValueError("issuer and instrument identifiers are required")
        if self.statement_type not in {"IFRS", "RAS", "unknown"}:
            raise ValueError("statement_type must be IFRS, RAS or unknown")
        for value in (self.period_start, self.period_end, self.published_at, self.retrieved_at):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("all statement timestamps must be timezone-aware")
        if self.period_start >= self.period_end:
            raise ValueError("financial period must have positive duration")
        if self.published_at > self.retrieved_at:
            raise ValueError("retrieval cannot precede original publication")
        if self.revision < 1:
            raise ValueError("revision must be positive")
        if self.retrieval_url is not None:
            retrieval = urlparse(self.retrieval_url)
            if retrieval.scheme != "https" or not retrieval.hostname:
                raise ValueError("retrieval_url must be HTTPS when supplied")
        if not self.currency.strip() or not self.unit.strip():
            raise ValueError("currency and measurement unit are required")
        parsed_url = urlparse(self.source_url)
        if parsed_url.scheme != "https" or not parsed_url.hostname:
            raise ValueError("financial statement source URL must be HTTPS")
        if not re.fullmatch(r"[0-9a-f]{64}", self.source_hash):
            raise ValueError("source_hash must be a lowercase SHA-256 digest")
        copied_metrics = dict(self.metrics)
        if not copied_metrics:
            raise ValueError("at least one financial metric is required")
        if any(not isinstance(key, str) or not key.strip() for key in copied_metrics):
            raise ValueError("financial metric names must be non-empty strings")
        if any(not isinstance(value, Decimal) or not value.is_finite() for value in copied_metrics.values()):
            raise ValueError("financial metric values must be finite Decimal values")
        object.__setattr__(self, "metrics", MappingProxyType(copied_metrics))

    def eligible_at(self, decision_at: datetime) -> bool:
        if decision_at.tzinfo is None or decision_at.utcoffset() is None:
            return False
        return self.published_at <= decision_at and self.retrieved_at <= decision_at
