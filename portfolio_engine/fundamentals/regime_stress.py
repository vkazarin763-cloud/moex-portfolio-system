"""Offline, paper-only factor stress for a Market Regime AI v2 snapshot.

Exposures are explicitly supplied % NAV linear factor sensitivities, not holdings,
prices or fitted betas. The shocks below are illustrative and not predictions.
"""
import argparse
import json
from datetime import datetime, timedelta, timezone
from math import isfinite

MSK = timezone(timedelta(hours=3))
COUNTS = {"equities": (12, 10), "metals": (4, 3), "energy": (3, 3), "fx": (3, 3)}
LABELS = {"TREND_UP", "TREND_DOWN", "RANGE", "PANIC", "RECOVERY",
          "HIGH_VOLATILITY", "MIXED", "UNKNOWN"}
# Percent shocks, no estimation or recommendation of portfolio weights.
SHOCKS = {"broad_up": 5.0, "broad_down": -5.0, "range_up": 1.0, "range_down": -1.0}
DIRECTION = {"TREND_UP": 1, "TREND_DOWN": -1, "PANIC": -1, "RECOVERY": 1}


def number(x):
    return type(x) in (float, int) and isfinite(x)


def instant(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timezone_required")
    return dt.astimezone(MSK)


def closed_end(t):
    if t.weekday() > 4 or not 10 <= t.hour <= 19:
        return None
    return t.replace(minute=0, second=0, microsecond=0)


def inspect(report, decision):
    """Fail closed: assess only the group itself, never inherit another group."""
    if not isinstance(report, dict) or type(report.get("schema_version")) is not int or report["schema_version"] != 2 or any(
        report.get(k) is not v for k, v in (
            ("paper_only", True), ("trading_enabled", False), ("automatic_switching", False)
        )
    ):
        raise ValueError("not_v2_paper_snapshot")
    groups = report.get("groups")
    if not isinstance(groups, dict) or set(groups) != set(COUNTS):
        raise ValueError("bad_groups")
    try:
        received = instant(report["as_of"])
        fresh = timedelta(0) <= decision - received <= timedelta(minutes=75)
        # Input must describe the latest closed H1 bar, not a prior cut.
        fresh = fresh and closed_end(received) is not None and closed_end(received) == closed_end(decision)
    except (ValueError, KeyError, TypeError, AttributeError):
        received, fresh = None, False
    results = {}
    for key, (size, minimum) in COUNTS.items():
        g = groups[key]
        reason = "invalid_group"
        if not fresh:
            reason = "snapshot_stale_future_or_outside_session"
        elif not isinstance(g, dict):
            pass
        elif g.get("classification_valid") is not True:
            reason = "classifier_invalid"
        else:
            try:
                coverage, base = g["coverage"], g["baseline_days"]
                regime = g["regime"]
                end, start = instant(g["bar_end"]), instant(g["bar_start"])
                move, breadth = g["market_move_pct"], g["advance_share"]
                valid_metrics = (all(number(g[k]) for k in (
                    "market_move_pct", "advance_share", "dispersion_pct",
                    "typical_same_hour_pct", "prior_session_pct", "volatility_ratio"
                )) and 0 <= breadth <= 1 and g["dispersion_pct"] >= 0
                    and g["typical_same_hour_pct"] >= 0 and g["volatility_ratio"] >= 0)
                if (g.get("group") == key and g.get("paper_only") is True
                    and g.get("trading_enabled") is False and instant(g["as_of"]) == received
                    and type(coverage) is int and minimum <= coverage <= size
                    and len(g["universe"]) == len(set(g["universe"])) == size
                    and isinstance(g["moves_pct"], dict) and len(g["moves_pct"]) == coverage
                    and set(g["moves_pct"]) <= set(g["universe"])
                    and all(number(x) for x in g["moves_pct"].values())
                    and type(base) is int and base >= 8 and regime in LABELS - {"UNKNOWN"}
                    and start == end - timedelta(hours=1) and end == closed_end(decision)
                    and end <= received and valid_metrics):
                    contradictory = (
                        (regime in ("TREND_UP", "RECOVERY") and (move <= 0 or breadth < .66))
                        or (regime in ("TREND_DOWN", "PANIC") and (move >= 0 or breadth > .34))
                        or (regime == "RANGE" and not .33 < breadth < .67)
                    )
                    if contradictory:
                        reason = "label_conflicts_with_metrics"
                    else:
                        results[key] = {"regime": regime, "usable": True, "reason": None}
                        continue
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        results[key] = {"regime": "UNKNOWN", "usable": False, "reason": reason}
    return results


def stress(report, exposures, decision):
    """Independent signed factor exposures; refuse unknown mappings, nonfinite data."""
    if decision.tzinfo is None:
        raise ValueError("timezone_required")
    decision = decision.astimezone(MSK)
    if not isinstance(exposures, list) or not exposures:
        raise ValueError("explicit_exposures_required")
    agg = {k: {"net": 0.0, "gross": 0.0} for k in COUNTS}
    seen = set()
    for item in exposures:
        if not isinstance(item, dict) or set(item) != {"id", "group", "sensitivity_pct_nav"}:
            raise ValueError("invalid_exposure")
        if not isinstance(item["id"], str) or not item["id"] or item["id"] in seen:
            raise ValueError("duplicate_or_invalid_id")
        seen.add(item["id"])
        key, weight = item["group"], item["sensitivity_pct_nav"]
        if key not in COUNTS or not number(weight) or abs(weight) > 1000:
            raise ValueError("invalid_group_or_sensitivity")
        agg[key]["net"] += weight
        agg[key]["gross"] += abs(weight)
    if sum(g["gross"] for g in agg.values()) > 1000:
        raise ValueError("illustrative_gross_limit_exceeded")
    assessments = inspect(report, decision)
    exposed = [k for k, x in agg.items() if x["gross"]]
    active = {k: assessments[k] for k in exposed}
    dirs = {DIRECTION[x["regime"]] for x in active.values() if x["regime"] in DIRECTION}
    if not exposed:
        combined = "NO_EXPOSURE"
    elif any(not x["usable"] for x in active.values()):
        combined = "INSUFFICIENT"
    elif len(dirs) > 1:
        combined = "DIVERGENT"
    elif len(dirs) == 1 and all(x["regime"] in DIRECTION for x in active.values()):
        combined = "SAME_DIRECTION"
    else:
        combined = "MIXED_OR_NON_DIRECTIONAL"
    # Shocks are static even when live evidence is missing; distinct from regime assessment.
    scenarios = {name: round(sum(x["net"] * shock / 100 for x in agg.values()), 8)
                 for name, shock in SHOCKS.items()}
    adverse = -sum(abs(agg[k]["net"]) * 5 / 100 for k in COUNTS)
    for k in COUNTS:
        g, x = assessments[k], agg[k]
        direction = DIRECTION.get(g["regime"])
        g.update(net_sensitivity_pct_nav=round(x["net"], 8), gross_sensitivity_pct_nav=round(x["gross"], 8),
                 alignment=("NO_EXPOSURE" if not x["gross"] else "UNKNOWN" if not g["usable"]
                           else "NON_DIRECTIONAL" if direction is None or x["net"] == 0
                           else "ALIGNED" if direction * x["net"] > 0 else "OPPOSED"))
    return {"research_only": True, "paper_only": True, "trading_enabled": False,
            "automatic_switching": False, "weight_changes": False,
            "decision_at": decision.isoformat(), "combined_status": combined,
            "groups": assessments, "static_scenario_shocks_pct": SHOCKS,
            "static_scenario_pnl_pct_nav": scenarios,
            "independent_adverse_5pct_pnl_pct_nav": round(adverse, 8),
            "note": "Illustrative linear sensitivity, not VaR or expected return. No costs, leverage nonlinearity or inferred exposures. Intraday regime is not a long-term valuation or trade signal."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regime", required=True)
    parser.add_argument("--exposures", required=True)
    parser.add_argument("--decision-at", required=True)
    args = parser.parse_args()
    with open(args.regime, encoding="utf-8") as f:
        report = json.load(f)
    with open(args.exposures, encoding="utf-8") as f:
        exposures = json.load(f)
    print(json.dumps(stress(report, exposures, instant(args.decision_at)), allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
