"""Cost and funding robustness grid for the Carver MOEX diagnostic."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from research.carver_moex.build_carver_idm_sensitivity import build_report as build_idm_report
from research.carver_moex.carver_robustness import (
    build_rule_weight_subsystem_pnl_sensitivity,
    build_portfolio_weight_idm_sensitivity,
)


def build_cost_funding_report(backtest: dict, market: dict, funding_items: list[dict]) -> dict:
    funding = {item["instrument"]: item for item in funding_items}
    idm_reports = build_idm_report(backtest)["reports"]
    variants = {}
    for ticks in (0.5, 1.0, 2.0):
        for funding_enabled in (True, False):
            variant_funding = funding if funding_enabled else {
                secid: {
                    **item,
                    "observations": [
                        {**row, "swap_rate": 0.0}
                        for row in item["observations"]
                    ],
                }
                for secid, item in funding.items()
            }
            pnl = build_rule_weight_subsystem_pnl_sensitivity(
                market, variant_funding, backtest["instruments"],
                backtest["carver_ewmac_forecasts"],
                cost_ticks_per_side=ticks,
            )
            portfolio = build_portfolio_weight_idm_sensitivity(pnl, idm_reports)
            label = f"ticks_{ticks:g}_funding_{'on' if funding_enabled else 'off'}"
            variants[label] = {
                "ticks_per_execution_side": ticks,
                "official_funding_included": funding_enabled,
                "cost_model": pnl["cost_model"],
                "out_of_sample_common_start": pnl["out_of_sample_common_start"],
                "instrument_results": {
                    rule: {
                        secid: {
                            "full_net": item["full"],
                            "oos_net": item["out_of_sample"],
                            "full_gross_plus_funding": item["gross_plus_funding_full"],
                            "observations": item["sample"],
                        }
                        for secid, item in scenario["instruments"].items()
                    }
                    for rule, scenario in pnl["scenarios"].items()
                },
                "portfolio_results": portfolio["rule_weight_scenarios"],
            }
    return {
        "schema_version": 1,
        "status": "research_diagnostic_only",
        "variants": variants,
        "comparisons": {
            "funding_effect": "Compare funding_on vs funding_off at the same tick cost. This isolates official SWAPRATE cashflows while keeping price P/L and trading-cost assumptions unchanged.",
            "tick_cost_effect": "Compare 0.5, 1.0 and 2.0 ticks per execution side with funding status held constant.",
        },
        "limitations": [
            "All P/L is normalized per instrument to a 1-RUB daily cash-volatility target before candidate instrument weights and IDM; it is not account return or actual contract P/L.",
            "Fractional risk units are diagnostic and are not executable contracts.",
            "IDM is based on the equal-rule-weight subsystem correlation history and is held fixed across rule-weight scenarios.",
            "Tick costs are modeled proxies, not observed historical bid/ask fills; exchange fees, taxes, financing and market impact are not included.",
            "Funding-off is a counterfactual diagnostic, not an available trading mode.",
            "No instrument weights, rule weights, capital target, positions or live orders are approved or generated.",
        ],
        "positions_generated": False,
        "capital_or_risk_sizing_performed": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backtest", required=True)
    parser.add_argument("--market", required=True)
    parser.add_argument("--funding", nargs="+", required=True)
    parser.add_argument("--output", required=True)
    backtest = json.loads(Path(parser.parse_args().backtest).read_text(encoding="utf-8"))
    args = parser.parse_args()
    market = json.loads(Path(args.market).read_text(encoding="utf-8"))
    funding = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.funding]
    report = build_cost_funding_report(backtest, market, funding)
    Path(args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "variants": len(report["variants"]),
        "positions_generated": False,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
