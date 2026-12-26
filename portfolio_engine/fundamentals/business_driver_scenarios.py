"""Publish the separately reviewed business-driver scenarios as a diagnostic only.

No input from brokerage orders, no position sizing, no valuation. The earlier
forecast registry/vintage remains immutable. Different horizons are not combined.
"""
import argparse
from datetime import date
import json
from pathlib import Path
from . import phosagro_business_drivers as phor
from . import cherkizovo_business_drivers as gche
from . import yandex_business_drivers as ydex

REVIEW_DAY = date(2026, 12, 26)
MODEL_VERSION = "2026-12-26.business-drivers.1"
CASES = {"downside", "base", "upside"}
MODELS = {"PHOR": phor.build, "GCHE": gche.build, "YDEX": ydex.build}

def check(row, ticker):
    if row["ticker"] != ticker or row["research_only"] is not True or row["trading_enabled"] is not False:
        raise ValueError("identity or research guard")
    if row.get("approved", False) is not False or row.get("eligible", False) is not False:
        raise ValueError("approval forbidden")
    if (row.get("verified_fair_value_rub") is not None or row.get("fair_value") is not None or
        row.get("approved_valuation",False) is not False or row.get("approved_valuations",0)!=0 or
        row.get("verified_fair_values",0)!=0 or row.get("verified_forecasts",0)!=0):
        raise ValueError("valuation forbidden")
    scenarios = row["scenarios"]
    keys = set(scenarios) if isinstance(scenarios, dict) else {x["case"] for x in scenarios}
    if keys != CASES or len(scenarios) != 3:
        raise ValueError("three explicit cases required")
    if not row.get("historical") or not (row.get("sources") or row.get("source")) or not row.get("limitations"):
        raise ValueError("missing primary-source history or limitations")
    return row

def build(as_of):
    if not REVIEW_DAY <= as_of < date(2027, 1, 1):
        raise ValueError("initial prospective vintage closed; new review required")
    rows = []
    for ticker, model in MODELS.items():
        try:
            row = check(model(as_of), ticker)
            rows.append(dict(row, status="explicit_hypothesis_not_forecast", approved=False, eligible=False, verified_fair_value_rub=None))
        except (ValueError, KeyError, TypeError, ArithmeticError, OSError) as exc:
            rows.append(dict(ticker=ticker, status="blocked", blocker=str(exc)[:180],
                             research_only=True, trading_enabled=False, approved=False, eligible=False, verified_fair_value_rub=None))
    ready = sum(r["status"] == "explicit_hypothesis_not_forecast" for r in rows)
    return dict(research_only=True, trading_enabled=False, as_of=as_of.isoformat(), model_version=MODEL_VERSION,
                rows=rows, summary=dict(issuers=len(rows), scenario_issuers=ready,
                                        case_count=3*ready, approved_valuations=0, verified_expected_returns=0),
                limitations=["separate illustrative business sensitivities; no probability or predicted equity return",
                             "source periods, units and horizons differ; do not aggregate directly or treat scenario cash proxies as distributable FCF",
                             "never replace or retrospectively alter the initial forecast registry"])

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build(args.as_of)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+"\n")
    print("BUSINESS DRIVER SCENARIOS", result["summary"], [(r["ticker"], r["status"], r.get("blocker")) for r in result["rows"]])

if __name__ == "__main__":
    main()
