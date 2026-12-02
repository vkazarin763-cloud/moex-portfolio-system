"""Validate the low-evidence hypothesis proposal emitted by MOEX TradingAgents.

This format is intentionally distinct from evaluated strategy reports. It cannot
be promoted to the strategy registry or interpreted as backtest evidence.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "schemas" / "strategy-hypothesis-proposal.schema.json"


def validate_proposal(proposal: dict[str, Any]) -> list[str]:
    with SCHEMA_PATH.open("r", encoding="utf-8") as handle:
        schema = json.load(handle)
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(proposal), key=lambda error: list(map(str, error.absolute_path)))
    return [f"{'.'.join(map(str, error.absolute_path)) or '<root>'}: {error.message}" for error in errors]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proposal", type=Path)
    args = parser.parse_args()
    with args.proposal.open("r", encoding="utf-8") as handle:
        proposal = json.load(handle)
    errors = validate_proposal(proposal)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    print("Hypothesis proposal schema: VALID")
    print("Evidence decision: INSUFFICIENT_EVIDENCE")
    print("Evaluated strategy registry: BLOCKED (separate backtest and independent validation required)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
