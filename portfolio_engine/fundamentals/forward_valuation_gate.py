"""Research-only prospective valuation gate. No price feed, orders or weights.

V2 forecasts are operating/earnings observations, not free cash flows or equity
values. Only tagged synthetic bridges are evaluated in this initial module.
"""
import argparse
from decimal import Decimal as D, InvalidOperation
from pathlib import Path
from . import research_overview as overview
from .forecast_registry import atomic_new
from .valuation_engine import fcff_equity, bank_value

BANKS = {"SBER", "DOMRF"}
REQUIRED = {
    "financial": (
        "verified_owner_equity_and_share_class_claim_scope",
        "verified_current_outstanding_shares_by_equal_economic_rights",
        "matched_IFRS_owner_profit_to_book_and_forward_ROE",
        "verified_regulatory_capital_payout_capacity_and_clean_surplus",
        "explicit_discount_terminal_growth_and_payout_scenarios",
    ),
    "nonfinancial": (
        "verified_forward_FCFF_from_operational_and_earnings_forecasts",
        "verified_tax_capex_working_capital_and_lease_consistency",
        "verified_debt_cash_nonoperating_assets_minority_other_claim_bridge",
        "verified_current_outstanding_shares_by_equal_economic_rights",
        "explicit_WACC_terminal_FCFF_and_growth_scenarios",
    ),
}

def num(value):
    if isinstance(value, bool):
        raise ValueError("boolean is not a number")
    try:
        n = D(str(value))
    except InvalidOperation as exc:
        raise ValueError("invalid number") from exc
    if not n.is_finite():
        raise ValueError("nonfinite")
    return n

def money(value):
    return str(num(value).quantize(D("0.01")))

def gates(report):
    if report["research_only"] is not True or report["trading"] is not False:
        raise ValueError("not a research overview")
    groups = {}
    seen = set()
    for forecast in report["forecasts"]:
        key, target = forecast["id"], forecast["target"]
        if not key or key in seen:
            raise ValueError("duplicate or missing forecast id")
        seen.add(key)
        groups.setdefault(target["ticker"], []).append({
            "id": key, "metric": target["metric"], "scope": target["scope"],
            "unit": target["unit"], "currency": target["currency"],
            "end": target["end"], "base": forecast["base"],
            "range": forecast["bounds"], "forecast_status": forecast["status"]})
    rows = []
    for ticker, forecasts in sorted(groups.items()):
        sector = "financial" if ticker in BANKS else "nonfinancial" if ticker in {"NVTK","GCHE","X5","YDEX"} else None
        reasons = list(REQUIRED[sector]) if sector else ["verified_sector_route_required"]
        if ticker == "SBER":
            reasons.append("RPBU_profit_is_not_IFRS_group_owner_profit")
        if ticker == "DOMRF":
            reasons.append("IFRS_group_profit_is_not_ordinary_share_attributable_profit")
        if ticker == "X5":
            reasons.append("revenue_forecast_does_not_establish_cash_flow")
        if ticker == "NVTK":
            reasons.append("JV_share_in_production_not_group_FCFF_scope")
        if ticker == "GCHE":
            reasons.append("sales_volume_forecast_does_not_establish_cash_flow")
        if ticker == "YDEX":
            reasons.append("GTV_not_revenue_or_cash_flow_and_segments_must_not_overlap")
        rows.append({"ticker":ticker,"sector_route":sector,"forecasts":forecasts,
                     "model":"bank_DDM_residual_income" if sector=="financial" else "FCFF_EV_equity" if sector else None,
                     "status":"blocked_missing_reviewed_bridge","missing":reasons,
                     "conditional_rub_per_share":None,"verified_fair_value":None,"eligible":False})
    return rows

def analyze_synthetic(packet):
    """Illustrative sensitivity only; reject any packet purporting to be real."""
    if packet.get("synthetic") is not True or not str(packet.get("ticker","")).startswith("SYNTH_"):
        raise ValueError("only explicitly synthetic packets supported")
    if packet.get("currency")!="RUB" or packet.get("unit")!="million RUB" or packet.get("scope")!="ordinary_attributable":
        raise ValueError("currency/scale/claim scope mismatch")
    if packet.get("equal_claims") is not True or packet.get("basis_reviewed_in_fixture") is not True:
        raise ValueError("share class or accounting basis unresolved")
    shares = num(packet["outstanding_shares"])
    if shares<=0 or shares!=shares.to_integral_value():
        raise ValueError("invalid outstanding share count")
    scenarios = packet["scenarios"]
    if set(scenarios)!={"stress","base","upside"}:
        raise ValueError("missing scenario")
    results={}
    for name in ("stress","base","upside"):
        s=scenarios[name]
        r,g=num(s["discount"]),num(s["growth"])
        if not D(0)<r<D(1) or not D(0)<=g<r:
            raise ValueError("invalid rates")
        if packet["sector_route"]=="nonfinancial":
            if packet.get("cash_basis")!="FCFF_after_tax_capex_wc_before_financing" or packet.get("lease_basis")!="net_of_lease_cash_and_exclude_lease_debt":
                raise ValueError("cash or lease basis mismatch")
            flows=[num(x) for x in s["annual_fcff"]]
            if len(flows)!=3 or flows[-1]<=0 or num(s["terminal_next"])!=flows[-1]*(1+g):
                raise ValueError("missing horizon/terminal bridge")
            if set(packet["ev_bridge"])!={"debt","excess_cash","nonoperating_assets","minorities","other_senior_claims"}:
                raise ValueError("incomplete EV bridge")
            bridge={k:num(v) for k,v in packet["ev_bridge"].items()}
            x=fcff_equity(flows,r,unit="million RUB",terminal_next=num(s["terminal_next"]),growth=g,**bridge)
            equity=x["equity_residual"]
            terminal_ratio=x["terminal_pv"]/x["operating_value"] if x["operating_value"]>0 else None
        elif packet["sector_route"]=="financial":
            if packet.get("capital_basis")!="ordinary_clean_surplus" or packet.get("capital_payout_review_fixture") is not True:
                raise ValueError("bank capital/payout scope missing")
            if "annual_fcff" in s:
                raise ValueError("bank must not use FCFF")
            div,explicit,terminal,ri,tp=bank_value(num(packet["owner_book"]),num(s["roe"]),num(s["payout"]),
                                                        num(s["terminal_roe"]),g,r,3)
            equity=explicit+terminal
            terminal_ratio=terminal/equity
        else:
            raise ValueError("unsupported route")
        if equity<=0:
            return dict(ticker=packet["ticker"],synthetic=True,status="withheld_nonpositive_residual",
                        scenario=name,conditional_rub_per_share=None,eligible=False)
        results[name]={"rub_per_share":money(equity*D(10)**6/shares),
                       "terminal_fraction":None if terminal_ratio is None else str(terminal_ratio.quantize(D("0.0001")))}
    points=[num(results[k]["rub_per_share"]) for k in ("stress","base","upside")]
    if not points[0]<=points[1]<=points[2]:
        raise ValueError("nonmonotonic scenario assumptions")
    return dict(ticker=packet["ticker"],synthetic=True,status="illustrative_conditional_range_only",
                cases=results,range_rub_per_share=[str(points[0]),str(points[2])],
                verified_fair_value=None,eligible=False)

def fixtures():
    terms=[("stress","0.20","0.02","80","0.13"),("base","0.17","0.03","100","0.18"),("upside","0.15","0.04","120","0.23")]
    common=dict(synthetic=True,currency="RUB",unit="million RUB",scope="ordinary_attributable",
                outstanding_shares="10000000",equal_claims=True,basis_reviewed_in_fixture=True)
    nonfin=dict(common,ticker="SYNTH_INDUSTRIAL",sector_route="nonfinancial",
        cash_basis="FCFF_after_tax_capex_wc_before_financing",lease_basis="net_of_lease_cash_and_exclude_lease_debt",
        ev_bridge=dict(debt="100",excess_cash="20",nonoperating_assets="0",minorities="10",other_senior_claims="0"),
        scenarios={k:dict(discount=r,growth=g,annual_fcff=[flow]*3,terminal_next=str(D(flow)*(1+D(g)))) for k,r,g,flow,roe in terms})
    bank=dict(common,ticker="SYNTH_BANK",sector_route="financial",capital_basis="ordinary_clean_surplus",
        capital_payout_review_fixture=True,owner_book="800",
        scenarios={k:dict(discount=r,growth=g,roe=roe,payout="0.5",terminal_roe=roe) for k,r,g,flow,roe in terms})
    return [nonfin,bank]

def build(report=None, synthetic=False):
    report=overview.overview() if report is None else report
    rows=gates(report)
    return dict(research_only=True,trading=False,eligible=False,changed_weights=False,
        observation_manifest=report["scorecard"]["extended_pin"],issuers=len(rows),
        forecasts=sum(len(r["forecasts"]) for r in rows),verified_fair_values=0,rows=rows,
        synthetic_examples=[analyze_synthetic(x) for x in fixtures()] if synthetic else [],
        note="No public-data valuation bridge reviewed for V2 forecasts. No real price range or portfolio decision.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--synthetic",action="store_true")
    args=parser.parse_args()
    result=build(synthetic=args.synthetic)
    atomic_new(args.output,result)
    print("Forward valuation gate",result["issuers"],result["forecasts"],result["verified_fair_values"])

if __name__=="__main__":
    main()
