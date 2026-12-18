from datetime import date
from research.carver_moex.fetch_sberf_roll_history import CONTRACTS, OUTPUT_PREFIX

def test_sberf_manifest_is_explicit_and_chronological():
    secids=[item["secid"] for item in CONTRACTS]
    expiries=[date.fromisoformat(item["expiry_date"]) for item in CONTRACTS]
    assert len(secids)==len(set(secids))
    assert expiries==sorted(expiries)
    assert all(secid.startswith("SR") for secid in secids)
    assert OUTPUT_PREFIX=="carver-sberf-2024-2027"

def test_sberf_manifest_contains_only_audited_contracts():
    assert [item["secid"] for item in CONTRACTS]==[
        "SRH4","SRM4","SRU4","SRZ4",
        "SRH5","SRM5","SRU5","SRZ5",
        "SRH6","SRM6","SRU6","SRZ6",
        "SRH7",
    ]
