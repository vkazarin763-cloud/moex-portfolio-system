"""Deterministic issuer operating sensitivities. No forecasts, prices or orders."""
from decimal import Decimal
from pathlib import Path
import json

D = Decimal

def build(source):
    if source.get("research_only") is not True or source.get("trading_enabled") is not False:
        raise ValueError("Research-only source required")
    issuers = {r["ticker"]: r for r in source["issuers"]}
    if len(issuers) != len(source["issuers"]) or set(issuers) != {"MTSS","NVTK","PHOR","PLZL","YDEX"}:
        raise ValueError("Unexpected universe")
    def metric(t, k, unit):
        row = issuers[t]
        matches = [m for m in row["metrics"] if m["metric"] == k]
        if len(matches) != 1 or matches[0].get("unit",source["units_default"]) != unit:
            raise ValueError("Metric or unit mismatch: " + t + " " + k)
        n = D(str(matches[0]["value"]))
        if not n.is_finite() or n <= 0:
            raise ValueError("Positive finite source value required")
        return n
    def output(t, name, unit, base, adverse, favorable, assumptions, inputs):
        return {"ticker":t,"period_end":issuers[t]["period_end"],
                "source_url":issuers[t]["source_url"],"source_status":issuers[t]["status"],
                "metric":name,"unit":unit,"base":str(base),"adverse":str(adverse),
                "favorable":str(favorable),"assumptions":assumptions,
                "inputs":{k:str(v) for k,v in inputs.items()},
                "adverse_change_pct":str((100*(adverse/base-1)).quantize(D("0.01"))),
                "favorable_change_pct":str((100*(favorable/base-1)).quantize(D("0.01"))),
                "limitations":issuers[t]["limitations"]}
    results=[]
    for t,k in (("MTSS","oibda"),("YDEX","adjusted_ebitda")):
        r=metric(t,"revenue","billion RUB")
        e=metric(t,k,"billion RUB")
        # Algebraic form avoids decimal division of repeating fractions.
        results.append(output(t,k,"billion RUB",e,D(".95")*(e-r*D(".01")),
            D("1.05")*(e+r*D(".01")),
            "Revenue +/-5%, margin +/-1 percentage point; hypothetical joint shock",
            {"revenue":r,"operating_measure":e,"one_pp_at_base_revenue":r*D(".01")}))
    r=metric("PHOR","revenue","billion RUB")
    g=metric("PHOR","gross_profit","billion RUB")
    c=r-g
    if c<=0: raise ValueError("Invalid implied cost of sales")
    results.append(output("PHOR","gross_profit","billion RUB",g,
        r*D(".95")-c*D("1.05"),r*D("1.05")-c*D(".95"),
        "Revenue +/-5%, implied cost of sales -/+5%; no price-volume attribution",
        {"revenue":r,"gross_profit":g,"implied_cost_of_sales":c}))
    o=metric("NVTK","operating_cash_flow","billion RUB")
    c=metric("NVTK","cash_capex","billion RUB")
    if o<=c: raise ValueError("Positive baseline proxy required for percent change")
    results.append(output("NVTK","ocf_less_cash_capex","billion RUB",o-c,
        o*D(".90")-c*D("1.10"),o*D("1.10")-c*D(".90"),
        "OCF +/-10%, cash capex -/+10%; not issuer FCF or distributable cash",
        {"ocf":o,"cash_capex":c}))
    c=metric("PLZL","total_cash_cost_per_ounce","USD/oz")
    q=metric("PLZL","gold_sold","thousand oz")
    row=output("PLZL","total_cash_cost_per_ounce","USD/oz",c,
        c*D("1.10"),c*D(".90"),"Unit cost +/-10%; no profit projection",
        {"tcc":c,"gold_sold_thousand_oz":q})
    row["illustrative_price_sensitivity"]={"price_change_USD_per_oz":"100",
        "gross_sales_change_million_USD":str(q*100/1000),
        "assumptions":"All reported sold ounces receive the same price change; constant volume; ignores hedges, taxes, costs and other revenue. Not profit."}
    results.append(row)
    return {"research_only":True,"trading_enabled":False,"as_of":source["as_of"],
            "scenario_type":"illustrative_nonprobabilistic_operating_shocks",
            "rows":sorted(results,key=lambda r:r["ticker"]),
            "limitations":["Scenarios are illustrative assumptions, not estimated probabilities, forecasts or comparable issuer stress scores.",
                           "Different metrics, periods and currencies; no portfolio or trading decisions.",
                           "No empirical calibration; no share price or return forecast."]}

if __name__=="__main__":
    src=Path(__file__).with_name("interim_2026_sources.json")
    report=build(json.loads(src.read_text()))
    print(json.dumps(report,ensure_ascii=False,indent=2))
