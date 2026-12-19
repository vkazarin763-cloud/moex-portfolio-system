import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from portfolio_engine.fundamentals.issuer_mapping import (
    InstrumentIssuerMapping, IssuerIdentity, load_issuer_registry, resolve_issuer,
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

    def test_registry_loader_accepts_only_fresh_unique_evidence(self):
        record = {
            "secid": "GAZP", "isin": "RU0007661625", "emitent_id": 1234,
            "instrument_evidence_url": "https://iss.moex.com/iss/engines/stock/markets/shares/securities.json",
            "instrument_evidence_excerpt": "MOEX proof",
            "instrument_evidence_sha256": hashlib.sha256(b"MOEX proof").hexdigest(),
            "disclosure_company_id": 17,
            "disclosure_company_title": "ПАО Газпром",
            "disclosure_evidence_url": "https://www.e-disclosure.ru/portal/files.aspx?id=17&type=3",
            "disclosure_evidence_excerpt": "disclosure proof",
            "disclosure_evidence_sha256": hashlib.sha256(b"disclosure proof").hexdigest(),
            "issuer": {
                "inn": "7736050003", "legal_name": "ПАО Газпром",
                "evidence_url": "https://www.nalog.gov.ru/example",
                "evidence_excerpt": "issuer proof",
                "evidence_sha256": hashlib.sha256(b"issuer proof").hexdigest(),
                "verified_at": "2026-12-18T00:00:00+00:00",
                "verification_method": "official_registry",
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text(json.dumps({"schema_version": 1, "mappings": [record]}), encoding="utf-8")
            loaded = load_issuer_registry(path, as_of=datetime(2026, 12, 19, tzinfo=timezone.utc))
            self.assertEqual([item.secid for item in loaded], ["GAZP"])

    def test_registry_rejects_duplicate_and_stale_records(self):
        record = {
            "secid": "GAZP", "isin": "",
            "instrument_evidence_url": "https://iss.moex.com/iss/engines/stock/markets/shares/securities.json",
            "instrument_evidence_excerpt": "MOEX proof",
            "instrument_evidence_sha256": hashlib.sha256(b"MOEX proof").hexdigest(),
            "disclosure_company_id": 17,
            "disclosure_company_title": "ПАО Газпром",
            "disclosure_evidence_url": "https://www.e-disclosure.ru/portal/files.aspx?id=17&type=3",
            "disclosure_evidence_excerpt": "disclosure proof",
            "disclosure_evidence_sha256": hashlib.sha256(b"disclosure proof").hexdigest(),
            "issuer": {
                "inn": "7736050003", "legal_name": "ПАО Газпром",
                "evidence_url": "https://www.nalog.gov.ru/example",
                "evidence_excerpt": "issuer proof",
                "evidence_sha256": hashlib.sha256(b"issuer proof").hexdigest(),
                "verified_at": "2024-01-01T00:00:00+00:00",
                "verification_method": "official_registry",
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text(json.dumps({"schema_version": 1, "mappings": [record]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "stale"):
                load_issuer_registry(path, as_of=datetime(2026, 12, 19, tzinfo=timezone.utc))
            record["issuer"]["verified_at"] = "2026-12-18T00:00:00+00:00"
            path.write_text(json.dumps({"schema_version": 1, "mappings": [record, record]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate SECID"):
                load_issuer_registry(path, as_of=datetime(2026, 12, 19, tzinfo=timezone.utc))

    def test_committed_registry_evidence_hashes_and_mappings_validate(self):
        registry = Path(__file__).parents[1] / "fundamentals" / "issuer_registry.json"
        mappings = load_issuer_registry(
            registry, as_of=datetime(2026, 12, 19, 12, tzinfo=timezone.utc),
        )
        self.assertEqual({item.secid for item in mappings}, {"GAZP", "SBER", "LKOH"})
        self.assertEqual(len({item.issuer.inn for item in mappings}), 3)
        self.assertEqual({item.secid: item.emitent_id for item in mappings}, {"GAZP": 711, "SBER": 484, "LKOH": 770})
        disclosure_ids = {item.secid: item.disclosure_company_id for item in mappings}
        self.assertEqual(disclosure_ids, {"GAZP": 934, "SBER": 3043, "LKOH": 17})

    def test_missing_or_ambiguous_mapping_fails_closed(self):
        mapping = InstrumentIssuerMapping("GAZP", "RU0007661625", None, self.identity())
        with self.assertRaises(LookupError):
            resolve_issuer("SBER", [mapping])
        with self.assertRaises(LookupError):
            resolve_issuer("GAZP", [mapping, mapping])


if __name__ == "__main__":
    unittest.main()
