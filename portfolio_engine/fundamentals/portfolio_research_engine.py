"""Portfolio-level evidence and common-factor diagnostics, not trade selection."""
import json
from pathlib import Path
from collections import Counter
from decimal import Decimal as D
from datetime import datetime,timezone,date
from portfolio_engine.fundamentals.integrated_issuer_research import load,index

# Qualitative channels to investigate, not measured exposures or signed betas.
CHANNELS={
    "utility":("tariffs","capital_investment","refinancing"),
    "holding":("subsidiary_values","holding_discount","parent_debt"),
    "oil_gas":("commodity_prices","fx","tax_regime","refinancing"),
    "gold_mining":("gold_price","fx","production_costs","refinancing"),
    "metals":("commodity_prices","fx","production_costs","refinancing"),
    "chemicals":("commodity_prices","fx","production_costs","refinancing"),
    "bank":("policy_rate","credit_losses","regulatory_capital"),
    "retail":("domestic_demand","inflation","policy_rate","refinancing"),
    "telecom":("domestic_demand","policy_rate","refinancing","capital_investment"),
    "technology":("domestic_demand","policy_rate","capital_investment","regulatory_capital"),
}
def number(value):
    x=D(str(value))
    if not x.is_finite(): raise ValueError("Nonfinite scenario")
    return x

def conditional_span(rows,field):
    # No probability, no implied upside, no comparisons with a market quote.
    values=[number(r[field]) for r in rows if r.get(field) is not None]
    return {"minimum":str(min(values)),"maximum":str(max(values)),
        "computed_cases":len(values),"missing_cases":len(rows)-len(values)} if values else None

def common_shock_pnl(weights,scenario_returns):
    """Generic arithmetic for externally supplied hypothetical exposures only.
    Inputs dimensionless, same currency and horizon, one common shock.
    Signed weights are exposure/NAV, returns are total returns before costs.
    No allocation algorithm and no automatic use of issuer-specific scenarios.
    """
    if not weights or set(weights)!=set(scenario_returns): raise ValueError("Incomplete common scenario")
    w={k:number(v) for k,v in weights.items()}
    r={k:number(v) for k,v in scenario_returns.items()}
    if any(v < -1 for v in r.values()): raise ValueError("Invalid unlevered asset total return")
    return {"gross_exposure":str(sum(map(abs,w.values()))),"net_exposure":str(sum(w.values())),
        "hypothetical_pnl_fraction_of_nav":str(sum(w[k]*r[k] for k in w))}

def build(d,h,now):
    rows=index(d["rows"])
    age=(now-datetime.fromisoformat(d["observed_at"])).total_seconds()
    if not 0<=age<=86400: raise ValueError("Research snapshot stale")
    output=[]; factors={}; all_gaps=Counter()
    for k,r in rows.items():
        sector=r["sector"]; val=r["valuation"]; forecast=r["annual_cash_research"] or {}
        channels=CHANNELS.get(sector,())
        for factor in channels: factors.setdefault(factor,[]).append(k)
        period=r["financial_period_end"]
        days=(now.date()-date.fromisoformat(period)).days if period else None
        if days is not None and days<0: raise ValueError("Future financial period")
        # No missing data is interpreted as poor investment quality.
        gaps=[]
        if not sector: gaps.append("group_business_and_primary_reporting")
        if not r["financial_facts"]: gaps.append("financial_facts")
        if not forecast.get("scenarios"): gaps.append("annual_scenario_inputs")
        gaps+=["verified_group_valuation","current_share_class_market_value","liquidity_and_instrument_eligibility","common_macro_shock_total_returns","issuer_debt_or_regulatory_capital_capacity"]
        if not d["market_context_usable"]: gaps.append("current_market_context")
        if r["current_context"]["news_status"]!="complete": gaps.append("news_coverage")
        if r["current_context"]["financial_fields_to_verify"]: gaps.append("primary_disclosure_review")
        all_gaps.update(gaps)
        scenario_rows=val["scenarios"]
        # Scenario outputs stay on their original basis and cannot be aggregated.
        span=conditional_span(scenario_rows,"conditional_rub_per_share")
        projected=[x["projected"] for x in forecast.get("scenarios",[])]
        residual=conditional_span(projected,"residual_after_lease")
        stage="sector_source_required" if not sector else "conditional_valuation_research" if span else "annual_cash_research" if forecast else "sector_diagnostic"
        output.append({"issuer_key":k,"tickers":r["tickers"],"ticker":r["ticker"],"sector":sector,
            "research_stage":stage,"financial_period_end":period,"financial_period_age_days":days,
            "conditional_value_span_rub_per_share":span,"annual_cash_residual_span":residual,
            "annual_cash_unit":forecast.get("unit"),"factor_channels":list(channels),
            "research_gaps":gaps,"valuation_missing_inputs":val["missing_inputs"],
            "research_actions":r["research_actions"],"portfolio_eligibility":"not_assessed_missing_validated_inputs",
            "expected_total_return":None,"position":None,"weight":None,"investment_signal":None})
    shared=[{"factor":f,"issuer_count":len(keys),"issuer_keys":keys,
        "exposure_magnitude":None,"exposure_direction":None} for f,keys in sorted(factors.items())]
    counts={"issuers":len(output),"sector_mapped":sum(bool(r["sector"]) for r in output),
        "conditional_value_ranges":sum(r["conditional_value_span_rub_per_share"] is not None for r in output),
        "annual_cash_ranges":sum(r["annual_cash_residual_span"] is not None for r in output),
        "validated_portfolio_eligible":0,"common_factor_channels":len(shared)}
    out={"research_only":True,"trading_enabled":False,"source_sha256":h,"observed_at":now.isoformat(),
        "counts":counts,"stage_counts":dict(Counter(r["research_stage"] for r in output)),
        "gap_counts":dict(all_gaps),"common_factor_dependencies":shared,"rows":output,
        "portfolio_positions":None,"portfolio_weights":None,"portfolio_return_forecast":None,
        "limitations":["Factor mapping is a preliminary sector-level research hypothesis, not measured correlation or exposure.",
          "Conditional value ranges do not represent verified fair values, expected returns or comparable uncertainty intervals.",
          "No common macro scenario with issuer total returns exists yet. Do not aggregate unrelated company-specific stress cases.",
          "No target position count, long/short ratio, allocation, or orders. Missing market eligibility and validated valuations block assessment."]}
    return out


def main():
    d,h=load("integrated_issuer_research.json")
    out=build(d,h,datetime.now(timezone.utc))
    counts,output,shared=out["counts"],out["rows"],out["common_factor_dependencies"]
    Path("portfolio_research_engine.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Портфельное исследование","",str(counts),"","| Эмитент | Отрасль | Условный диапазон, руб./акцию |","|---|---|---|"]
    for r in output:
        if r["sector"]:
            s=r["conditional_value_span_rub_per_share"]
            lines.append("| "+r["ticker"]+" | "+r["sector"]+" | "+(s["minimum"]+" ... "+s["maximum"] if s else "нет")+" |")
    lines+=["","## Общие экономические зависимости","| Фактор | Число эмитентов |","|---|---:|"]
    lines += ["| "+x["factor"]+" | "+str(x["issuer_count"])+" |" for x in shared]
    lines+=["","Диапазоны условные, не оценки доходности. Экспозиции не измерены. Позиции не сформированы."]
    Path("portfolio_research_engine.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("PORTFOLIO_RESEARCH",json.dumps(counts),flush=True)
    print("PORTFOLIO_FACTORS",json.dumps({r["factor"]:r["issuer_count"] for r in shared}),flush=True)
if __name__=="__main__": main()
