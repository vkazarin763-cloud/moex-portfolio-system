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
    funding_scenarios = {"base": 1.0, "half": 0.5, "zero": 0.0, "reversed_half": -0.5}
    for ticks in (0.5, 1.0, 2.0, 3.0, 4.0):
        for funding_label, funding_factor in funding_scenarios.items():
            variant_funding = {
                secid: {
                    **item,
                    "observations": [
                        {**row, "swap_rate": float(row["swap_rate"]) * funding_factor}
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
            label = f"ticks_{ticks:g}_funding_{funding_label}"
            variants[label] = {
                "ticks_per_execution_side": ticks,
                "funding_scenario": funding_label,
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
    execution_delay_variants = {}
    # Base official funding is held fixed here. Each case changes only the
    # number of sessions between the signal close and the position used.
    for lag in (1, 2, 3):
        for ticks in (1.0, 2.0, 3.0, 4.0):
            delayed = build_rule_weight_subsystem_pnl_sensitivity(
                market, funding, backtest["instruments"],
                backtest["carver_ewmac_forecasts"],
                cost_ticks_per_side=ticks,
                forecast_lag_sessions=lag,
            )
            execution_delay_variants[f"lag_{lag}_ticks_{ticks:g}"] = {
                "forecast_lag_sessions": lag,
                "ticks_per_side": ticks,
                "instruments": {
                    rule: {
                        secid: {
                            "full_net": item["full"],
                            "out_of_sample_net": item["out_of_sample"],
                            "six_month_segments": item["six_month_segments"],
                            "observations": item["sample"],
                        }
                        for secid, item in scenario["instruments"].items()
                    }
                    for rule, scenario in delayed["scenarios"].items()
                },
            }
    return {
        "schema_version": 1,
        "status": "research_diagnostic_only",
        "variants": variants,
        "execution_delay_sensitivity": {
            "status": "research_diagnostic_only",
            "baseline_lag_sessions": 1,
            "tested_lags_sessions": [1, 2, 3],
            "tested_ticks_per_side": [1.0, 2.0, 3.0, 4.0],
            "funding_scenario": "official_base",
            "variants": execution_delay_variants,
            "method": "Rebuilds causal subsystem P/L with forecast signal from 1, 2 or 3 prior sessions; volatility scaling remains based on the immediately prior session. Official funding and Finam sell commission are retained. IDM/portfolio aggregation is intentionally omitted because delayed returns require a fresh correlation and IDM history.",
        },
        "comparisons": {
            "funding_effect": "Compare base, half-rate, zero-rate and sign-reversed half-rate SWAPRATE scenarios at the same tick cost; zero and reversal are counterfactual stresses.",
            "tick_cost_effect": "Compare 0.5, 1, 2, 3 and 4 ticks per side at each funding stress level.",
        },
        "limitations": [
            "All P/L is normalized per instrument to a 1-RUB daily cash-volatility target before candidate instrument weights and IDM; it is not account return or actual contract P/L.",
            "Fractional risk units are diagnostic and are not executable contracts.",
            "IDM is based on the equal-rule-weight subsystem correlation history and is held fixed across rule-weight scenarios.",
            "Tick costs are modeled proxies, not observed historical bid/ask fills; exchange fees, taxes, financing and market impact are not included.",
            "Half, zero and sign-reversed funding are mechanical counterfactual stresses, not forecasts of MOEX funding.",
            "No instrument weights, rule weights, capital target, positions or live orders are approved or generated.",
            "Execution-delay sensitivity is a historical stress test, not a fill simulator; delayed fills, bid/ask spread and market impact are not observed.",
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
    args = parser.parse_args()
    backtest = json.loads(Path(args.backtest).read_text(encoding="utf-8"))
    market = json.loads(Path(args.market).read_text(encoding="utf-8"))
    funding = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.funding]
    report = build_cost_funding_report(backtest, market, funding)
    Path(args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "variants": len(report["variants"]),
        "ticks_per_side": [0.5, 1.0, 2.0, 3.0, 4.0],
        "funding_scenarios": ["base", "half", "zero", "reversed_half"],
        "positions_generated": False,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
