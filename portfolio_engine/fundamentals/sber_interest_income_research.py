"""Conditional Sber interest-income model, using explicitly dated issuer inputs."""
from datetime import date, datetime, timezone
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
import json

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only source required")
    return d

def positive(x):
    v=D(str(x))
    if not v.is_finite() or v<=0: raise ValueError("Positive finite input required")
    return v

def rounded(x):
    return str(x.quantize(D(".01")))

def interest_scenarios(actual,guidance):
    nii=positive(actual["net_interest_income"])
    old_nim=positive(actual["nim_pct"])/100
    new_nim=positive(guidance["annual_average_nim_pct_approx"])/100
    old_cor=positive(actual["cor_pct"])
    new_cor=positive(guidance["cor_pct_approx"])
    # The 9/12 year convention creates a normalized annual run rate, not FY2026 earnings.
    annual_reference=nii/(D(9)/12)
    implied_earning_asset_proxy=annual_reference/old_nim
    break_even_growth=old_nim/new_nim-1
    scenarios=[]
    for growth_pct in (D(0),D(5),D(10),D(15)):
        modeled_assets=implied_earning_asset_proxy*(1+growth_pct/100)
        conditional_nii=modeled_assets*new_nim
        scenarios.append({"assumed_change_in_average_earning_asset_base_pct":str(growth_pct),
                          "assumed_annual_nim_pct":str(new_nim*100),
                          "conditional_annual_nii_billion_rub":rounded(conditional_nii),
                          "change_vs_annualized_9m_reference_pct":rounded((conditional_nii/annual_reference-1)*100),
                          "change_vs_annualized_9m_reference_billion_rub":rounded(conditional_nii-annual_reference)})
    return {
         "annualized_9m_nii_reference_billion_rub":rounded(annual_reference),
         "implied_average_earning_asset_proxy_billion_rub":rounded(implied_earning_asset_proxy),
         "break_even_average_earning_asset_growth_pct":rounded(break_even_growth*100),
         "scenarios":scenarios,
         "normalized_credit_cost_example":{"hypothetical_constant_credit_base_billion_rub":"1000",
             "cost_at_interim_cor_billion_rub":rounded(D(1000)*old_cor/100),
             "cost_at_guidance_cor_billion_rub":rounded(D(1000)*new_cor/100),
             "difference_billion_rub":rounded(D(1000)*(new_cor-old_cor)/100)},
    }

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    refresh=load("issuer_information_refresh.json")
    rules=load("issuer_rule_research.json")
    h=sha256(raw).hexdigest()
    if rules["source_sha256"]!=h or rules["observed_at"]!=refresh["observed_at"]:
        raise ValueError("Snapshot mismatch")
    ledger_path=Path(__file__).with_name("sber_interest_income_evidence_2026_12_20.json")
    ledger=load(ledger_path)
    actual=ledger["actual"]; guidance=ledger["guidance"]
    snapshot_date=datetime.fromisoformat(refresh["observed_at"]).date()
    retrieved=date.fromisoformat(ledger["retrieved_date"])
    if retrieved>datetime.now(timezone.utc).date():
        raise ValueError("Future source retrieval")
    for record in (actual,guidance):
        if date.fromisoformat(record["publication_date"])>snapshot_date:
            raise ValueError("Source published after reference snapshot")
        if not record["source_url"].startswith("https://www.sberbank.com/"):
            raise ValueError("Unexpected source")
    if (ledger["ticker"]!="SBER" or actual["basis"]!="group IFRS" or actual["unit"]!="billion RUB"
        or actual["period_start"]!="2026-01-01" or actual["period_end"]!="2026-09-30"
        or guidance["period_start"]!="2027-01-01" or guidance["period_end"]!="2027-12-31"):
        raise ValueError("Source scope mismatch")
    checks={"net_income":("billion RUB","net_income"),
            "net_interest_margin":("percent","nim_pct"),"cost_of_risk":("percent","cor_pct"),
            "capital_adequacy_N20_0":("percent","capital_adequacy_N20_0_pct")}
    comparisons=[]
    for metric,(unit,key) in checks.items():
        matches=[e for e in rules["evidence"].values() if e["ticker"]=="SBER" and e["type"]=="financial"
                 and e["data"].get("metric")==metric and e["data"].get("unit")==unit
                 and e["data"].get("period_end")==actual["period_end"]]
        if len(matches)!=1 or positive(matches[0]["data"]["value"])!=positive(actual[key]):
            raise ValueError("Sber baseline discrepancy: "+metric)
        comparisons.append({"metric":metric,"evidence_id":matches[0]["id"],"value":str(actual[key])})
    out={"research_only":True,"trading_enabled":False,"ticker":"SBER",
         "source_sha256":h,"snapshot_observed_at":refresh["observed_at"],
         "additional_source_retrieved_date":ledger["retrieved_date"],
         "analysis_created_at":datetime.now(timezone.utc).isoformat(),
         "ledger_sha256":sha256(ledger_path.read_bytes()).hexdigest(),
         "status":"conditional_interest_income_model_not_profit_forecast",
         "source_evidence":ledger,"baseline_comparisons":comparisons,
         **interest_scenarios(actual,guidance),
         "limitations":["The annualized 9m reference is a mathematical run rate, not FY2026 results or a seasonally adjusted forecast.",
            "Rounded NIM and 9/12-year convention imply an approximate earning-asset proxy, not a disclosed balance.",
            "0/5/10/15% average earning-asset growth are author-selected hypothetical inputs, not management guidance or probabilities.",
            "Management loan growth targets cannot substitute for average earning-asset growth.",
            "Credit-cost example is normalized, not a forecast of the actual bank's credit charges.",
            "No net profit forecast, fair value, share-price target, ranking, allocations, trading or historical calibration."]}
    Path("sber_interest_income_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Sber conditional 2027 net interest income","Source: "+actual["source_url"],
           "Guidance: "+guidance["source_url"],"Annualized nine-month reference (RUB bn): "+out["annualized_9m_nii_reference_billion_rub"],
           "Break-even earning-asset growth: "+out["break_even_average_earning_asset_growth_pct"]+"%",
           "| Assumed asset growth | NIM | Conditional annual NII (RUB bn) | Change vs reference |",
           "|---:|---:|---:|---:|"]
    for s in out["scenarios"]:
        lines.append("| "+s["assumed_change_in_average_earning_asset_base_pct"]+"% | "+s["assumed_annual_nim_pct"]+"% | "+s["conditional_annual_nii_billion_rub"]+" | "+s["change_vs_annualized_9m_reference_pct"]+"% |")
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("sber_interest_income_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("SBER_INTEREST_MODEL",json.dumps({k:out[k] for k in ("annualized_9m_nii_reference_billion_rub","implied_average_earning_asset_proxy_billion_rub","break_even_average_earning_asset_growth_pct","scenarios","normalized_credit_cost_example")}))
    print("SBER_INTEREST_COVERAGE",len(comparisons),len(out["scenarios"]))
if __name__=="__main__":
    main()
