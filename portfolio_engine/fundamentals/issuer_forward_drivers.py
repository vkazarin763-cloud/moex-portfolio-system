"""2027 external macro scenarios and transparent conditional driver equations."""
import json
from datetime import datetime,date
from decimal import Decimal as D
from pathlib import Path
from hashlib import sha256

UNIVERSE={"MTSS","NVTK","PHOR","PLZL","YDEX","SBER","X5","GMKN"}
# Equations specify the missing business-specific data; they are not fitted coefficients.
DRIVERS={
 "MTSS":{"model":"Telecom/financial-services sum of segments",
    "equations":["segment_revenue = subscriber_count * revenue_per_subscriber + other_revenue",
                 "segment_oibda = segment_revenue * segment_oibda_margin",
                 "annual_interest_change = average_rate_sensitive_debt * change_in_effective_rate"],
    "required":["2026 segment annual results and consolidation eliminations","2027 subscriber and ARPU assumptions by segment","margin and capex plans","floating-rate debt and refinancing schedule","bank funding and credit losses"],
    "macro_channels":["annual_average_key_rate","year_end_inflation","real_gdp_growth"]},
 "NVTK":{"model":"Gas/LNG volumes, realized prices, cash flows and joint ventures",
    "equations":["sales_revenue = sum(sold_volume * realized_price * currency_conversion)",
                 "cash_residual = operating_cash_flow - cash_capex"],
    "required":["2027 gas/LNG volumes by destination","contract-linked realized prices and discounts","currency mix and export/logistics costs","joint venture cash distributions","capex, taxes and working capital"],
    "macro_channels":["annual_average_key_rate","oil_tax_reference_annual_average","annual_average_USD_RUB"]},
 "PHOR":{"model":"Fertilizer sales and raw-material cost bridge",
    "equations":["revenue = sum(product_volume * realized_product_price)",
                 "gross_profit = revenue - sum(input_volume * unit_input_cost) - other_cost_of_sales",
                 "annual_interest_change = average_rate_sensitive_debt * change_in_effective_rate"],
    "required":["2026 full-year product volumes and realized prices","2027 product mix and prices","sulfur/ammonia/potash/gas input consumption and prices","updated refinancing schedule","capex, taxes and working capital"],
    "macro_channels":["annual_average_key_rate","annual_average_USD_RUB","year_end_inflation"]},
 "PLZL":{"model":"Gold sales, costs and investment",
    "equations":["gold_sales_revenue = sold_ounces * realized_gold_price",
                 "cash_cost_reference = sold_ounces * total_cash_cost_per_ounce"],
    "required":["2027 production and sales ounces","realized price and FX assumptions","cost scope and ore grades","royalties, tax and capex","currency-consistent earnings"],
    "macro_channels":["annual_average_USD_RUB","annual_average_key_rate","year_end_inflation"]},
 "YDEX":{"model":"Segment revenue, profitability and capital requirements",
    "equations":["segment_ebitda = segment_revenue * adjusted_segment_ebitda_margin",
                 "group_adjusted_ebitda = sum(segment_ebitda) - unallocated_costs_and_eliminations"],
    "required":["2026 actual full-year segment results","2027 volume/price and margin assumptions by segment","fintech funding/credit costs","capex and share count"],
    "macro_channels":["annual_average_key_rate","year_end_inflation","real_gdp_growth"]},
 "SBER":{"model":"Bank interest margin, risk costs and capital",
    "equations":["net_interest_income = average_interest_earning_assets * annual_nim",
                 "credit_loss_charge_reference = average_relevant_credit_base * annual_cost_of_risk",
                 "net_income = operating_income - operating_expenses - impairment - taxes + other_net_items"],
    "required":["2027 average interest-earning assets and scope of NIM","2027 average relevant credit base and CoR definition","noninterest income and operating expense forecast","taxes, other items and capital constraints"],
    "macro_channels":["annual_average_key_rate","year_end_inflation","real_gdp_growth"]},
 "X5":{"model":"Retail traffic, ticket, network expansion and financing",
    "equations":["retail_revenue = number_of_transactions * average_ticket",
                 "operating_profit = revenue * operating_margin",
                 "net_income = operating_profit - net_finance_expense + other_net_items"],
    "required":["2026 comparable full-year IFRS16 and pre-IFRS16 results","2027 traffic, basket and new-store assumptions","gross margin, payroll and rent","debt, lease finance costs and taxes"],
    "macro_channels":["annual_average_key_rate","year_end_inflation","real_gdp_growth"]},
 "GMKN":{"model":"Metal sales by product and maintenance constraints",
    "equations":["metal_sales_revenue = sum(sold_metal_volume * realized_price)",
                 "ebitda = revenue - cash_operating_costs + other_ebitda_items"],
    "required":["2026 full-year metal sales and cost breakdown","2027 product sales volume including repair and inventories","realized prices and FX","maintenance capex, cash costs and working capital"],
    "macro_channels":["annual_average_USD_RUB","year_end_inflation","annual_average_key_rate"]}
}

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only source required")
    return d

def interval(values):
    if len(values)!=2: raise ValueError("Interval requires two bounds")
    low,high=map(lambda x:D(str(x)),values)
    if not low.is_finite() or not high.is_finite() or low>high:
        raise ValueError("Invalid bounds")
    return low,high

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    h=sha256(raw).hexdigest()
    refresh=load("issuer_information_refresh.json")
    forward=load("issuer_forward_research.json")
    if forward["source_sha256"]!=h or forward["observed_at"]!=refresh["observed_at"]:
        raise ValueError("Snapshot mismatch")
    today=datetime.fromisoformat(refresh["observed_at"]).date()
    here=Path(__file__)
    macro=load(here.with_name("cbr_forward_scenarios_2027.json"))
    phor=load(here.with_name("phor_annual_cost_evidence_2025.json"))
    x5=load(here.with_name("x5_confirmed_bond_terms_2026_12_19.json"))
    for source in (macro,phor,x5):
        if date.fromisoformat(source["retrieved_date"])>today:
            raise ValueError("Reference source collected after snapshot")
    if macro["period_start"]!="2027-01-01" or macro["period_end"]!="2027-12-31":
        raise ValueError("Wrong horizon")
    scenario_ids={s["id"] for s in macro["scenarios"]}
    if scenario_ids!={"base","disinflation","proinflation","risk"} or len(macro["scenarios"])!=4:
        raise ValueError("Macro coverage mismatch")
    obs=refresh.get("macro_refresh") or {}
    key_rate=None
    if obs.get("complete") is True and not obs.get("errors") and refresh.get("collectors",{}).get("macro")=="success":
        rates=[r for r in obs["rows"] if r["metric"]=="key_rate" and r["unit"]=="percent"]
        if len(rates)==1 and 0<= (today-date.fromisoformat(rates[0]["effective_date"])).days<=90:
            candidate=D(str(rates[0]["value"]))
            if candidate.is_finite() and candidate>=0: key_rate=candidate
    rate_examples=[]
    for s in macro["scenarios"]:
        lo,hi=interval(s["annual_average_key_rate"])
        interval(s["year_end_inflation"]); interval(s["real_gdp_growth"]); interval(s["oil_tax_reference_annual_average"])
        # Per 100 billion RUB of constant, entirely floating debt, 1:1 repricing, no spread/tax changes.
        # Neither actual issuer debt nor an estimated interest bill.
        rate_examples.append({"scenario":s["id"],"annual_average_key_rate_range":[str(lo),str(hi)],
            "hypothetical_rate_sensitive_debt_billion_rub":"100",
            "interest_component_billion_rub":[str(lo),str(hi)],
            "change_vs_constant_observed_key_rate_billion_rub":[str(lo-key_rate),str(hi-key_rate)] if key_rate is not None else None,
            "observed_key_rate_reference":str(key_rate) if key_rate is not None else None,
            "assumption":"Constant debt principal and full one-for-one annual repricing, unchanged spread; no issuer-specific estimate."})
    m=phor["metrics"]
    if phor["unit"]!="million RUB" or phor["period_end"]!="2025-12-31":
        raise ValueError("PHOR cost reference mismatch")
    input_names=("sulfur_and_sulfuric_acid","potassium_chloride","natural_gas","ammonia","ammonium_sulfate")
    if sum(D(str(m[k])) for k in input_names)!=D(str(m["raw_materials"])):
        raise ValueError("Raw-material subtotal mismatch")
    total=D(str(m["cost_of_sales"]))
    sulfur=D(str(m["sulfur_and_sulfuric_acid"]))
    phor_reference={"period_end":phor["period_end"],"source_url":phor["source_url"],
        "source_status":phor["source_status"],"cost_of_sales_million_rub":str(total),
        "raw_materials_share_of_cost_pct":str((D(str(m["raw_materials"]))/total*100).quantize(D(".01"))),
        "sulfur_share_of_cost_pct":str((sulfur/total*100).quantize(D(".01"))),
        "illustrative_sulfur_unit_price_change_pct":"10",
        "hypothetical_incremental_cost_million_rub":str(sulfur*D(".10")),
        "scheduled_2027_debt_as_of_2025_year_end":phor["debt_schedule"],
        "limitations":"2025 quantities and costs held constant, no offsets. Not a forecast of 2027 or verification of interim 2026."}
    if x5["ticker"]!="X5" or x5["legal_issuer"]!="ООО ИКС 5 ФИНАНС":
        raise ValueError("Unexpected bond issuer")
    issues={i["series"]:i for i in x5["issues"]}
    if len(issues)!=len(x5["issues"]) or set(issues)!={"003P-25","003P-26"}:
        raise ValueError("Unexpected issues")
    floating,fixed=issues["003P-25"],issues["003P-26"]
    for i in issues.values():
        if date.fromisoformat(i["placed_date"])>today or not i["source_url"].startswith("https://www.x5.ru/"):
            raise ValueError("Invalid issue provenance")
    if floating["coupon_type"]!="floating" or fixed["coupon_type"]!="fixed":
        raise ValueError("Coupon type mismatch")
    fl,fx,spread,coupon=map(lambda v:D(str(v)),(floating["nominal_billion_rub"],fixed["nominal_billion_rub"],floating["spread_pp"],fixed["coupon_pct"]))
    if not all(v.is_finite() and v>0 for v in (fl,fx,spread,coupon)):
        raise ValueError("Invalid bond terms")
    fixed_cost=fx*coupon/100
    bond_rows=[]
    for s in macro["scenarios"]:
        lo,hi=interval(s["annual_average_key_rate"])
        floating_cost=[fl*(r+spread)/100 for r in (lo,hi)]
        bond_rows.append({"scenario":s["id"],"floating_coupon_billion_rub":[str(v) for v in floating_cost],
            "fixed_coupon_billion_rub":str(fixed_cost),
            "total_coupon_reference_billion_rub":[str(v+fixed_cost) for v in floating_cost]})
    x5_reference={"source":x5,"scenario_rows":bond_rows,"annual_sensitivity_billion_rub_per_key_rate_pp":str(fl/100),
        "status":"conditional_gross_coupon_reference_not_group_finance_forecast"}
    fm={p["ticker"]:p for p in forward["rows"]}
    if len(fm)!=len(forward["rows"]) or set(fm)!=UNIVERSE: raise ValueError("Issuer coverage")
    profiles=[]
    for t,model in sorted(DRIVERS.items()):
        row={"ticker":t,**model,"management_guidance":fm[t]["management_guidance"],
             "status":"equations_defined_company_assumptions_missing",
             "numerical_2027_forecast":None}
        if t=="PHOR": row["dated_cost_reference"]=phor_reference
        if t=="X5": row["confirmed_bond_terms_sensitivity"]=x5_reference
        profiles.append(row)
        print("DRIVER_PROFILE",t,len(row["equations"]),len(row["required"]))
    out={"research_only":True,"trading_enabled":False,"observed_at":refresh["observed_at"],"source_sha256":h,
         "calendar_horizon":"2027","macro_scenarios":macro,
         "normalized_interest_examples":rate_examples,"profiles":profiles,
         "limitations":["External scenario ranges are not a joint distribution or probability weights.",
            "Economic equations expose missing company assumptions, not an automatic forecast.",
            "No conversion of global benchmarks into realized issuer prices, no arbitrary revenue growth, rankings or portfolio orders."]}
    Path("issuer_forward_drivers.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Calendar 2027 macro and business drivers",
        "| CBR scenario | Annual mean key rate | Year-end inflation | Real GDP growth |","|---|---:|---:|---:|"]
    for s in macro["scenarios"]:
        lines.append("| "+s["label"]+" | "+str(s["annual_average_key_rate"])+" | "+str(s["year_end_inflation"])+" | "+str(s["real_gdp_growth"])+" |")
    for p in profiles:
        lines+=["","## "+p["ticker"]+" — "+p["model"],"Missing inputs: "+", ".join(p["required"])]
    lines+=["","## Limitations"]+["- "+s for s in out["limitations"]]
    Path("issuer_forward_drivers.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("RATE_REFERENCE_EXAMPLES",json.dumps(rate_examples,ensure_ascii=False))
    print("PHOR_COST_REFERENCE",json.dumps(phor_reference,ensure_ascii=False))
    print("X5_BOND_COUPON_SCENARIOS",json.dumps(bond_rows,ensure_ascii=False))
    print("FORWARD_DRIVER_COVERAGE",len(profiles),len(rate_examples),sum(p["numerical_2027_forecast"] is not None for p in profiles))
if __name__=="__main__":
    main()
