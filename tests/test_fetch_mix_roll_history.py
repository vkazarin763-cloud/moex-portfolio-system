from datetime import date

from research.carver_moex.fetch_mix_roll_history import CONTRACTS, OUTPUT_PREFIX


def test_mix_contract_manifest_is_explicit_and_chronological():
    secids = [item["secid"] for item in CONTRACTS]
    expiries = [date.fromisoformat(item["expiry_date"]) for item in CONTRACTS]
    assert len(secids) == len(set(secids))
    assert expiries == sorted(expiries)
    assert all(secid.startswith("MX") for secid in secids)
    assert OUTPUT_PREFIX == "carver-mix-2024-2027"


def test_mix_manifest_contains_adjacent_quarterly_contracts():
    assert [item["secid"] for item in CONTRACTS] == [
        "MXH4", "MXM4", "MXU4", "MXZ4",
        "MXH5", "MXM5", "MXU5", "MXZ5",
        "MXH6", "MXM6", "MXU6", "MXZ6",
        "MXH7", "MXM7", "MXU7", "MXZ7",
    ]
