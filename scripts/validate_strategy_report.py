"""Validate TradingAgents research reports before local review.

Schema validity and paper-registry eligibility are deliberately separate:
a structurally valid CANDIDATE report is never eligible for the paper registry.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "schemas" / "strategy-research-report.schema.json"
EXPECTED_REPOSITORY = "vkazarin763-cloud/moex-tradingagents"


def load_schema() -> dict[str, Any]:
    with SCHEMA_PATH.open("r", encoding="utf-8") as handle:
        schema = json.load(handle)
    Draft202012Validator.check_schema(schema)
    return schema


def validate_report(report: dict[str, Any]) -> list[str]:
    """Return all schema/format errors; an empty list means structurally valid."""
    validator = Draft202012Validator(load_schema(), format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(report), key=lambda error: list(map(str, error.absolute_path)))
    return [
        f"{'.'.join(map(str, error.absolute_path)) or '<root>'}: {error.message}"
        for error in errors
    ]


def paper_registry_eligibility(report: dict[str, Any]) -> tuple[bool, str]:
    """Conservative gate; this does not replace independent local revalidation."""
    errors = validate_report(report)
    if errors:
        return False, "schema_validation_failed"
    source = report["source"]
    if source["repository"] != EXPECTED_REPOSITORY:
        return False, "untrusted_source_repository"
    if report["audit"]["status"] != "PASSED":
        return False, "independent_audit_not_passed"
    if report["decision"]["status"] != "CONFIRMATION_PASSED":
        return False, "confirmation_not_passed"
    if len(report["evaluation"]["windows"]) < 3:
        return False, "insufficient_evaluation_windows"
    return False, "requires_portfolio_system_independent_revalidation"


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    with args.report.open("r", encoding="utf-8") as handle:
        report = json.load(handle)
    errors = validate_report(report)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    eligible, reason = paper_registry_eligibility(report)
    print("Schema: VALID")
    print(f"Paper registry: {'ELIGIBLE FOR LOCAL REVALIDATION' if eligible else 'BLOCKED'} ({reason})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
