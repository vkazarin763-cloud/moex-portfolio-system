import unittest
from datetime import datetime, timezone

from portfolio_engine.fundamentals.issuer_mapping import (
    InstrumentIssuerMapping, IssuerIdentity, resolve_issuer,
)


class IssuerMappingTests(unittest.TestCase):
    def identity(self, inn="7736050003"):
        return IssuerIdentity(
            inn=inn,
            legal_name="ПАО Газпром",
            evidence_url="https://www.nalog.gov.ru/example",
            evidence_sha256="a" * 64,
            verified_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
            verification_method="official_registry",
        )

    def test_valid_inn_and_exact_secid_mapping(self):
        issuer = self.identity()
        mapping = InstrumentIssuerMapping(
            secid="GAZP", isin="RU0007661625", emitent_id=1234,
            issuer=issuer,
        )
        self.assertIs(resolve_issuer("GAZP", [mapping]), issuer)

    def test_invalid_inn_checksum_rejected(self):
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.identity("7736050004")

    def test_name_only_mapping_is_not_possible(self):
        with self.assertRaises(ValueError):
            IssuerIdentity(
                inn="",
                legal_name="ПАО Газпром",
                evidence_url="https://www.nalog.gov.ru/example",
                evidence_sha256="a" * 64,
                verified_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
                verification_method="official_registry",
            )

    def test_missing_or_ambiguous_mapping_fails_closed(self):
        mapping = InstrumentIssuerMapping("GAZP", "RU0007661625", None, self.identity())
        with self.assertRaises(LookupError):
            resolve_issuer("SBER", [mapping])
        with self.assertRaises(LookupError):
            resolve_issuer("GAZP", [mapping, mapping])


if __name__ == "__main__":
    unittest.main()
