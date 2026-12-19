"""Explicit, evidence-backed mapping between MOEX share tickers and issuers.

MOEX's trading symbol is not a legal-entity identifier. This module deliberately
does not infer an INN from a ticker, display name, group brand or fuzzy match.
A mapping is usable only after its issuer identity and evidence have been reviewed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
import json
from urllib.parse import parse_qs, urlparse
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
    instrument_evidence_url: str = ""
    instrument_evidence_excerpt: str = ""
    instrument_evidence_sha256: str = ""
    disclosure_company_id: int | None = None
    disclosure_company_title: str = ""
    disclosure_evidence_url: str = ""
    disclosure_evidence_excerpt: str = ""
    disclosure_evidence_sha256: str = ""
    scoring_profile: str = "industrial"

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Z0-9]{1,20}", self.secid):
            raise ValueError("MOEX SECID must be an uppercase alphanumeric identifier")
        if self.isin and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", self.isin):
            raise ValueError("ISIN has an invalid format")
        if self.emitent_id is not None and self.emitent_id <= 0:
            raise ValueError("MOEX emitent_id must be positive when supplied")
        if self.instrument_evidence_url:
            parsed = urlparse(self.instrument_evidence_url)
            if parsed.scheme != "https" or parsed.hostname != "iss.moex.com":
                raise ValueError("instrument evidence must come from official MOEX ISS HTTPS")
        if self.instrument_evidence_excerpt and sha256(self.instrument_evidence_excerpt.encode("utf-8")).hexdigest() != self.instrument_evidence_sha256:
            raise ValueError("MOEX instrument evidence excerpt SHA-256 mismatch")
        if self.disclosure_company_id is not None and self.disclosure_company_id <= 0:
            raise ValueError("Interfax disclosure company ID must be positive")
        if self.scoring_profile not in {"industrial", "bank"}:
            raise ValueError("unsupported fundamental scoring profile")
        if self.disclosure_evidence_url:
            parsed = urlparse(self.disclosure_evidence_url)
            query = parse_qs(parsed.query)
            if (parsed.scheme != "https" or parsed.hostname != "www.e-disclosure.ru"
                    or parsed.path.casefold() != "/portal/files.aspx"
                    or query.get("id") != [str(self.disclosure_company_id)]
                    or query.get("type") != ["3"]):
                raise ValueError("disclosure evidence must be the official Interfax RAS company index")
        if self.disclosure_evidence_excerpt and sha256(self.disclosure_evidence_excerpt.encode("utf-8")).hexdigest() != self.disclosure_evidence_sha256:
            raise ValueError("Interfax disclosure evidence excerpt SHA-256 mismatch")


def resolve_issuer(
    secid: str,
    mappings: tuple[InstrumentIssuerMapping, ...] | list[InstrumentIssuerMapping],
) -> IssuerIdentity:
    """Resolve only a unique exact SECID mapping; never fall back to names."""
    matches = [item.issuer for item in mappings if item.secid == secid]
    if len(matches) != 1:
        raise LookupError("issuer mapping is missing or ambiguous; manual verification required")
    return matches[0]



def load_issuer_registry(
    path: str | Path,
    *,
    as_of: datetime,
    max_age: timedelta = timedelta(days=365),
) -> tuple[InstrumentIssuerMapping, ...]:
    """Load a reviewed JSON registry and reject stale, duplicate or weak evidence."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")
    if max_age <= timedelta(0):
        raise ValueError("max_age must be positive")
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("issuer registry schema_version must be 1")
    records = payload.get("mappings")
    if not isinstance(records, list):
        raise ValueError("issuer registry mappings must be a list")
    result: list[InstrumentIssuerMapping] = []
    seen_secids: set[str] = set()
    seen_inns: dict[str, tuple[str, str, str]] = {}
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(f"issuer registry record {index} must be an object")
        issuer_data = record.get("issuer")
        if not isinstance(issuer_data, dict):
            raise ValueError(f"issuer registry record {index} has no issuer object")
        try:
            issuer_excerpt = str(issuer_data["evidence_excerpt"])
            if sha256(issuer_excerpt.encode("utf-8")).hexdigest() != str(issuer_data["evidence_sha256"]):
                raise ValueError("issuer evidence excerpt SHA-256 mismatch")
            verified_at = datetime.fromisoformat(issuer_data["verified_at"].replace("Z", "+00:00"))
            issuer = IssuerIdentity(
                inn=str(issuer_data["inn"]),
                legal_name=str(issuer_data["legal_name"]),
                evidence_url=str(issuer_data["evidence_url"]),
                evidence_sha256=str(issuer_data["evidence_sha256"]),
                verified_at=verified_at,
                verification_method=str(issuer_data["verification_method"]),
            )
            instrument_excerpt = str(record["instrument_evidence_excerpt"])
            instrument_hash = str(record["instrument_evidence_sha256"])
            if sha256(instrument_excerpt.encode("utf-8")).hexdigest() != instrument_hash:
                raise ValueError("MOEX instrument evidence excerpt SHA-256 mismatch")
            mapping = InstrumentIssuerMapping(
                secid=str(record["secid"]),
                isin=str(record.get("isin") or ""),
                emitent_id=record.get("emitent_id"),
                issuer=issuer,
                instrument_evidence_url=str(record["instrument_evidence_url"]),
                instrument_evidence_excerpt=instrument_excerpt,
                instrument_evidence_sha256=instrument_hash,
                disclosure_company_id=record.get("disclosure_company_id"),
                disclosure_company_title=str(record.get("disclosure_company_title") or ""),
                disclosure_evidence_url=str(record.get("disclosure_evidence_url") or ""),
                disclosure_evidence_excerpt=str(record.get("disclosure_evidence_excerpt") or ""),
                disclosure_evidence_sha256=str(record.get("disclosure_evidence_sha256") or ""),
                scoring_profile=str(record.get("scoring_profile") or "industrial"),
            )
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"issuer registry record {index} is incomplete: {exc}") from exc
        if mapping.secid in seen_secids:
            raise ValueError(f"duplicate SECID in issuer registry: {mapping.secid}")
        identity_evidence = (
            issuer.legal_name, issuer.evidence_url, issuer.evidence_sha256,
        )
        if issuer.inn in seen_inns and seen_inns[issuer.inn] != identity_evidence:
            raise ValueError(f"conflicting issuer identity evidence for INN: {issuer.inn}")
        if issuer.verified_at > as_of:
            raise ValueError(f"future issuer verification timestamp: {mapping.secid}")
        if (mapping.disclosure_company_id is None or not mapping.disclosure_company_title
                or not mapping.disclosure_evidence_url or not mapping.disclosure_evidence_excerpt
                or sha256(mapping.disclosure_evidence_excerpt.encode("utf-8")).hexdigest()
                != mapping.disclosure_evidence_sha256):
            raise ValueError(f"Interfax company identity evidence is incomplete: {mapping.secid}")
        if as_of - issuer.verified_at > max_age:
            raise ValueError(f"stale issuer verification evidence: {mapping.secid}")
        seen_secids.add(mapping.secid)
        seen_inns[issuer.inn] = identity_evidence
        result.append(mapping)
    return tuple(result)
