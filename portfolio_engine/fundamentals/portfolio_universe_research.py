"""Portfolio-universe research synthesis, without positions, weights or orders."""
import json
from pathlib import Path
from hashlib import sha256
from itertools import combinations
from datetime import datetime, date
from decimal import Decimal as D

UNIVERSE={"MTSS","NVTK","PHOR","PLZL","YDEX","SBER","X5","GMKN"}

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only input")
    return d

def index(rows):
    out={p["ticker"]:p for p in rows}
    if set(out)!=UNIVERSE or len(out)!=len(rows):
        raise ValueError("Issuer universe mismatch")
    return out

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    h=sha256(raw).hexdigest()
    refresh=load("issuer_information_refresh.json")
    dossiers=load("issuer_research_dossiers.json")
    scenarios=load("issuer_scenario_research.json")
    forward=load("issuer_forward_drivers.json")
    sber=load("sber_interest_income_research.json")
    for d in (dossiers,scenarios,forward):
        if d["source_sha256"]!=h or d["observed_at"]!=refresh["observed_at"]:
            raise ValueError("Research snapshot mismatch")
    if sber["source_sha256"]!=h or sber["snapshot_observed_at"]!=refresh["observed_at"]:
        raise ValueError("Sber source snapshot mismatch")
    analysis_at=datetime.fromisoformat(sber["analysis_created_at"])
    if date.fromisoformat(sber["additional_source_retrieved_date"])>analysis_at.date():
        raise ValueError("Additional source retrieval after analysis")
    ydex=None
    if Path("ydex_forward_operating_research.json").is_file():
        ydex=load("ydex_forward_operating_research.json")
        if ydex["source_sha256"]!=h or ydex["observed_at"]!=refresh["observed_at"] or ydex["ticker"]!="YDEX":
            raise ValueError("Yandex forward snapshot mismatch")
        if ydex["capital_report_sha256"]!=sha256(Path("ydex_capital_research.json").read_bytes()).hexdigest():
            raise ValueError("Yandex capital report mismatch")
    dm=index(dossiers["dossiers"]); sm=index(scenarios["rows"]); fm=index(forward["profiles"])
    factor_map={}
    rows=[]
    for t,p in sorted(dm.items()):
        channels=p["sector_context"]
        seen=set()
        for c in channels:
            k=c["factor"]
            if k in seen or c["ticker"]!=t: raise ValueError("Invalid sector channel")
            seen.add(k)
            factor_map.setdefault(k,[]).append({"ticker":t,"mechanism":c["mechanism"],
                "status":c["status"],"observation":c["observation"]})
        openq=p["open_questions"]
        pending_financial=list(dict.fromkeys(openq["financial_metrics"]))
        missing_ratios=openq["valuation_withheld"]
        # These are data gaps, not assessments of the issuer's quality or riskiness.
        blockers=[]
        if pending_financial: blockers.append("primary_financial_review_pending")
        if openq["sector_factors"]: blockers.append("sector_observations_missing")
        if missing_ratios or not p["valuation"]["ratios"]: blockers.append("valuation_coverage_incomplete")
        if not openq["market_cap_verified"]: blockers.append("market_cap_not_verified")
        if fm[t]["numerical_2027_forecast"] is None: blockers.append("company_forward_forecast_missing")
        if not openq["fair_value_estimated"]: blockers.append("fair_value_not_estimated")
        if p["news_pending"] or p["archived_events_primary_verification_pending"]:
            blockers.append("corporate_claims_pending")
        quantitative={"static_business_sensitivity":sm[t]}
        if t=="SBER":
            quantitative["conditional_annual_interest_income"]={k:sber[k] for k in (
                "status","break_even_average_earning_asset_growth_pct","scenarios","limitations",
                "additional_source_retrieved_date","analysis_created_at","ledger_sha256","source_evidence")}
        if t=="YDEX":
            if ydex is not None: quantitative["conditional_forward_operating_model"]=ydex
            else: blockers.append("ydex_forward_operating_model_unavailable")
        if t=="X5": quantitative["conditional_gross_coupon"]=fm[t]["confirmed_bond_terms_sensitivity"]
        if t=="PHOR": quantitative["dated_sulfur_cost_sensitivity"]=fm[t]["dated_cost_reference"]
        rows.append({"ticker":t,"period_end":p["financial_period_end"],"hypotheses":p["hypotheses"],
            "descriptive_valuation":p["valuation"],"quantitative_models":quantitative,
            "management_guidance":fm[t]["management_guidance"],"missing_forward_inputs":fm[t]["required"],
            "open_questions":openq,"news_pending":p["news_pending"],
            "archived_events_primary_verification_pending":p["archived_events_primary_verification_pending"],
            "data_blockers":blockers,"status":"research_only_no_allocation"})
        print("UNIVERSE_PROFILE",t,len(blockers),len(quantitative))
    common=[]
    for factor,channels in sorted(factor_map.items()):
        if len(channels)<2: continue
        common.append({"factor":factor,"issuer_count":len(channels),
                       "issuers":[c["ticker"] for c in channels],"channels":channels,
                       "interpretation":"Shared economic dependence only; direction and magnitude may differ."})
    # Count shared factors per pair; not correlation, covariance, beta or concentration by money.
    pairwise=[]
    for a,b in combinations(sorted(UNIVERSE),2):
        shared=[f["factor"] for f in common if a in f["issuers"] and b in f["issuers"]]
        if shared: pairwise.append({"issuers":[a,b],"shared_factors":shared})
    out={"research_only":True,"trading_enabled":False,"observed_at":refresh["observed_at"],
         "analysis_created_at":sber["analysis_created_at"],"source_sha256":h,
         "source_report_sha256":{name:sha256(Path(name).read_bytes()).hexdigest() for name in (
             "issuer_research_dossiers.json","issuer_scenario_research.json","issuer_forward_drivers.json",
             "sber_interest_income_research.json")},
         "collection_complete":refresh["collection_complete"],"macro_scenarios":forward["macro_scenarios"],
         "issuer_profiles":rows,"common_factor_dependencies":common,"shared_factor_pairs":pairwise,
         "portfolio_positions":None,"portfolio_weights":None,"portfolio_return_forecast":None,
         "limitations":["Universe-level research, not a held portfolio or trading recommendations.",
            "Shared-factor counts are not financial exposure weights or estimated correlations.",
            "Individual company models have different metrics, dates, units and assumptions; no summation.",
            "The Sber additional evidence was retrieved after the reference snapshot and is explicitly dated.",
            "No numerical 2027 earnings forecasts, price targets, fitted parameters, rankings, allocations or live orders."]}
    if ydex is not None:
        for name in ("ydex_capital_research.json","ydex_forward_operating_research.json"):
            out["source_report_sha256"][name]=sha256(Path(name).read_bytes()).hexdigest()
    Path("portfolio_universe_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Portfolio universe research","Reference snapshot: "+out["observed_at"],
           "Additional analysis: "+out["analysis_created_at"],"## Common economic dependencies",
           "| Factor | Companies | Coverage |","|---|---|---:|"]
    for f in common:
        lines.append("| "+f["factor"]+" | "+", ".join(f["issuers"])+" | "+str(f["issuer_count"])+"/8 |")
    lines+=["","## Research gaps by issuer","| Issuer | Open data blockers | Conditional models |",
            "|---|---:|---:|"]
    for p in rows:
        lines.append("| "+p["ticker"]+" | "+str(len(p["data_blockers"]))+" | "+str(len(p["quantitative_models"]))+" |")
    for p in rows:
        lines+=["","## "+p["ticker"],"Missing inputs: "+", ".join(p["missing_forward_inputs"])]
        for hypo in p["hypotheses"]:
            if hypo.get("hypothesis"): lines+=["- "+hypo["hypothesis"],"  - Next disclosure: "+hypo["check"]]
    lines+=["","## Limitations"]+["- "+s for s in out["limitations"]]
    Path("portfolio_universe_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("UNIVERSE_SHARED_FACTORS",json.dumps([{"factor":f["factor"],"issuers":f["issuers"]} for f in common]))
    print("UNIVERSE_RESEARCH_COVERAGE",len(rows),len(common),len(pairwise),
          sum(len(p["quantitative_models"]) for p in rows),
          sum("company_forward_forecast_missing" not in p["data_blockers"] for p in rows))
if __name__=="__main__":
    main()
