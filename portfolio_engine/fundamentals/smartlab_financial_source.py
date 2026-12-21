"""Offline secondary-source pilot. No HTTP, no valuation promotion."""
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path

FIELDS = {"revenue", "ebitda", "operating_cash_flow", "capex", "fcf", "net_debt"}
TICKERS = {"GAZP", "X5"}

def normalize(row):
    required = {"ticker", "period", "standard", "currency", "unit", "field", "value", "source_url", "retrieved_at"}
    if not required <= row.keys():
        raise ValueError("Missing evidence metadata")
    ticker = row["ticker"]
    if ticker not in TICKERS or row["field"] not in FIELDS:
        raise ValueError("Outside pilot scope")
    if row["standard"] not in {"IFRS", "RAS"} or row["currency"] != "RUB":
        raise ValueError("Unsupported accounting basis")
    if row["unit"] not in {"RUB", "million RUB", "billion RUB"}:
        raise ValueError("Unknown unit")
    if not row["source_url"].startswith("https://smart-lab.ru/q/" + ticker + "/f/"):
        raise ValueError("Unexpected source")
    if not row["period"] or not row["retrieved_at"]:
        raise ValueError("Missing period or retrieval date")
    try:
        value = Decimal(str(row["value"]))
    except InvalidOperation as exc:
        raise ValueError("Invalid value") from exc
    if not value.is_finite():
        raise ValueError("Nonfinite value")
    factor = {"RUB": 1, "million RUB": 10**6, "billion RUB": 10**9}[row["unit"]]
    return {**row, "value_rub": str(value * factor), "source": "smartlab",
            "status": "secondary_unverified", "eligible_for_valuation": False}

def load_local(path):
    raw = Path(path).read_bytes()
    rows = json.loads(raw)
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("Expected bounded list")
    return {"input_sha256": hashlib.sha256(raw).hexdigest(),
            "observations": [normalize(row) for row in rows]}

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Authorized local JSON evidence export")
    args = parser.parse_args()
    print(json.dumps(load_local(args.input), ensure_ascii=False, indent=2))
