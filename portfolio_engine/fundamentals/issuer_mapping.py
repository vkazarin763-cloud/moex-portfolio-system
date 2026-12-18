"""Explicit, evidence-backed mapping between MOEX share tickers and issuers.

MOEX's trading symbol is not a legal-entity identifier. This module deliberately
does not infer an INN from a ticker, display name, group brand or fuzzy match.
A mapping is usable only after its issuer identity and evidence have been reviewed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlparse
import re


def _valid_inn(value: str) -> bool:
    if not value.isdigit() or len(value) not in {10, 12}:
        return False
    digits = [int(x) for x in value]
    if len(digits) == 10:
        checksum = sum(d * w for d, w in zip(digits[:9], (2, 4, 10, 3, 5, 9, 4, 6, 8))) % 11 % 10
        return checksum == digits[9]
    check_11 = sum(d * w for d, w in zip(digits[:10], (7, 2, 4, 10, 3, 5, 9, 4, 6, 8))) % 11 % 10
    check_12 = sum(d * w for d, w in zip(digits[:11], (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8))) % 11 % 10
    return check_11 == digits[10] and check_12 == digits[11]


@dataclass(frozen=True)
class IssuerIdentity:
    inn: str
    legal_name: str
    evidence_url: str
    evidence_sha256: str
    verified_at: datetime
    verification_method: str

    def __post_init__(self) -> None:
        if not _valid_inn(self.inn):
            raise ValueError("issuer INN is invalid or fails its checksum")
        if not self.legal_name.strip():
            raise ValueError("issuer legal name is required")
        parsed = urlparse(self.evidence_url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("issuer evidence must be an HTTPS source URL")
        if not re.fullmatch(r"[0-9a-f]{64}", self.evidence_sha256):
            raise ValueError("issuer evidence SHA-256 must be 64 lowercase hex characters")
        if self.verified_at.tzinfo is None:
            raise ValueError("issuer verification timestamp must be timezone-aware")
        if self.verification_method not in {"official_registry", "issuer_disclosure", "manual_review"}:
            raise ValueError("unsupported issuer verification method")


@dataclass(frozen=True)
class InstrumentIssuerMapping:
    secid: str
    isin: str
    emitent_id: int | None
    issuer: IssuerIdentity

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Z0-9]{1,20}", self.secid):
            raise ValueError("MOEX SECID must be an uppercase alphanumeric identifier")
        if self.isin and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", self.isin):
            raise ValueError("ISIN has an invalid format")
        if self.emitent_id is not None and self.emitent_id <= 0:
            raise ValueError("MOEX emitent_id must be positive when supplied")


def resolve_issuer(
    secid: str,
    mappings: tuple[InstrumentIssuerMapping, ...] | list[InstrumentIssuerMapping],
) -> IssuerIdentity:
    """Resolve only a unique exact SECID mapping; never fall back to names."""
    matches = [item.issuer for item in mappings if item.secid == secid]
    if len(matches) != 1:
        raise LookupError("issuer mapping is missing or ambiguous; manual verification required")
    return matches[0]
