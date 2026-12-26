"""Offline, read-only V2 sidecar for operator diagnostics.

Intentionally no broker, scheduler, order or allocation interface.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import research_overview as v2
from .forecast_registry import digest, parse_clock, strict_json

SOURCE_COMMIT = "b6a403e01726f2913c81d1166b6d921d1f23cd82"
MAX_BYTES = 2 * 1024 * 1024
MAX_AGE_SECONDS = 7 * 86400  # diagnostic policy, not confidence or trading permission


def bounded_json(path):
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("empty or oversized report")
    return strict_json(raw)


def age(now, stamp):
    seconds = (now - parse_clock(stamp)).total_seconds()
    if seconds < 0:
        raise ValueError("future timestamp")
    return int(seconds)


def observe(report, now=None, journal=None, expected_head=None):
    """Validate all report fields against pinned public inputs, offline replay.

    External live-probe reports are not accepted: source bytes alone cannot
    attest a claimed retrieval time. No external inputs are copied to output.
    """
    now = now or datetime.now(timezone.utc)
    if (journal is None) != (expected_head is None):
        raise ValueError("journal requires expected head, and vice versa")
    canonical = v2.overview(folder=journal, refresh=False, now=now,
                            expected_head=expected_head)
    if digest(canonical) != digest(report):
        raise ValueError("report differs from verified offline reconstruction")
    s = canonical["scorecard"]
    e = canonical["expectations"]
    if (canonical["research_only"] is not True or canonical["trading"] is not False
            or s["change_weights"] is not False):
        raise ValueError("unexpected execution policy")
    forecasts = canonical["forecasts"]
    if not forecasts:
        raise ValueError("no registered targets")
    vintage_seconds = age(now, e["asof"])
    oldest = max(age(now, f["registered"]) for f in forecasts)
    coverage = dict(registered=s["registered"], pending=s["pending"], scored=s["scored"],
                    matched_consensus=e["active_consensus_count"], expectation_events=e["events"],
                    review_candidates=s["review_candidates"], minimum_periods=s["minimum_periods"])
    stale = max(vintage_seconds, oldest) > MAX_AGE_SECONDS
    reasons = ["public_source_freshness_not_verified_live",
               "separate_market_observation_not_loaded"]
    if stale:
        reasons.append("frozen_context_older_than_seven_days")
    if s["pending"]:
        reasons.append("awaiting_first_comparable_publication")
    if not e["active_consensus_count"]:
        reasons.append("no_matched_independent_consensus")
    if s["review_candidates"] == 0:
        reasons.append("forecast_skill_not_established")
    return dict(schema="portfolio.v2.shadow-observation/1",
                mode="read_only_diagnostic", research_only=True, trading=False,
                live_execution=False, recommendation=False, allocation_changes=False,
                status="stale_context" if stale else "observation_only",
                observed_at=now.isoformat(),
                provenance=dict(source_commit=SOURCE_COMMIT, report_digest=digest(canonical),
                    manifest_pin=s["extended_pin"], original_journal_head=s["original_head"],
                    input_mode=canonical["input_mode"], verification="offline_pinned_reconstruction",
                    expectation_asof=e["asof"], expectation_age_seconds=vintage_seconds,
                    oldest_registration_age_seconds=oldest,
                    max_vintage_age_seconds=MAX_AGE_SECONDS,
                    source_access=canonical["sources"]["public_ingest"]["mode"],
                    source_ci_reference=canonical["sources"]["public_ingest"]["run"],
                    source_retrieval_age_seconds=None,
                    source_freshness_verified=False,
                    independent_publication_attestation=False,
                    source_limitations={k:canonical["sources"][k] for k in ("SBER","DOMRF","X5_extension")}),
                coverage=coverage,
                market_observation=dict(status="not_loaded",
                    hypotheses=canonical["event_study"]["hypotheses"],
                    start=canonical["event_study"]["entry"], end=canonical["event_study"]["exit"]),
                reasons=reasons)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("report", type=Path)
    p.add_argument("--journal", type=Path)
    p.add_argument("--expected-head")
    args = p.parse_args()
    try:
        result = observe(bounded_json(args.report), journal=args.journal,
                         expected_head=args.expected_head)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        # Never output a copied report or possibly actionable payload on error.
        print("shadow observation rejected: " + type(exc).__name__, file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
