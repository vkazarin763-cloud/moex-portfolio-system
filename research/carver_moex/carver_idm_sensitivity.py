"""Causal IDM sensitivity diagnostics for explicitly supplied candidate weights.

Correlation snapshots are annual expanding estimates. Each snapshot becomes effective
on its date; daily raw IDM is then smoothed with an adjust=False EWMA (span 125).
This is a research diagnostic only: it does not select weights or create positions.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from research.carver_moex.carver_portfolio import diversification_multiplier


def build_idm_sensitivity(
    dates: Sequence[str],
    correlation_snapshots: Sequence[Mapping],
    candidate_weights: Mapping[str, Mapping[str, float]],
    *,
    smoothing_span: int = 125,
    maximum: float = 2.5,
) -> dict:
    if smoothing_span <= 0:
        raise ValueError("smoothing_span must be positive")
    ordered_dates = list(dates)
    if not ordered_dates or ordered_dates != sorted(set(ordered_dates)):
        raise ValueError("dates must be non-empty, unique and sorted")
    snapshots = sorted(correlation_snapshots, key=lambda row: row["date"])
    if not snapshots or len({row["date"] for row in snapshots}) != len(snapshots):
        raise ValueError("correlation snapshots must be non-empty with unique dates")
    if not candidate_weights:
        raise ValueError("at least one explicit candidate weight set is required")

    instruments = sorted(next(iter(candidate_weights.values())))
    if len(instruments) < 2:
        raise ValueError("at least two instruments are required")
    normalized_weights = {}
    for label, mapping in candidate_weights.items():
        if set(mapping) != set(instruments):
            raise ValueError(f"{label}: weight instruments must match")
        weights = [float(mapping[name]) for name in instruments]
        if any(not math.isfinite(w) or w < 0 for w in weights):
            raise ValueError(f"{label}: weights must be finite and non-negative")
        if not math.isclose(sum(weights), 1.0, rel_tol=0, abs_tol=1e-8):
            raise ValueError(f"{label}: weights must sum to 1")
        normalized_weights[label] = weights

    alpha = 2.0 / (smoothing_span + 1.0)
    active_snapshot = None
    snapshot_index = 0
    smoothed = {label: None for label in candidate_weights}
    rows = []
    for day in ordered_dates:
        while snapshot_index < len(snapshots) and snapshots[snapshot_index]["date"] <= day:
            active_snapshot = snapshots[snapshot_index]
            snapshot_index += 1
        if active_snapshot is None:
            continue
        corr_map = active_snapshot["correlations"]
        is_fallback = bool(active_snapshot.get("no_data_fallback", False))
        matrix = [[float(corr_map[left][right]) for right in instruments] for left in instruments]
        raw_values = {}
        smooth_values = {}
        for label, weights in normalized_weights.items():
            # A 0.99 matrix is only a placeholder when no observations exist,
            # not an estimated diversification benefit. Hold neutral IDM=1.0.
            raw = 1.0 if is_fallback else diversification_multiplier(weights, matrix, maximum=maximum)
            previous = smoothed[label]
            current = raw if previous is None else alpha * raw + (1.0 - alpha) * previous
            smoothed[label] = current
            raw_values[label] = raw
            smooth_values[label] = current
        rows.append({
            "date": day,
            "correlation_snapshot_date": active_snapshot["date"],
            "raw_idm": raw_values,
            "smoothed_idm": smooth_values,
        })
    return {
        "status": "research_diagnostic_only",
        "method": "annual expanding correlation snapshots held between refits; daily raw IDM smoothed with adjust=False EWMA",
        "smoothing_span_business_days": smoothing_span,
        "maximum": maximum,
        "candidate_weights": {label: dict(weights) for label, weights in candidate_weights.items()},
        "history": rows,
        "latest": rows[-1] if rows else None,
        "positions_generated": False,
        "weights_approved": False,
    }
