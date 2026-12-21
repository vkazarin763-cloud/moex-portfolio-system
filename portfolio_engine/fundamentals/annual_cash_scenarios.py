"""Reusable annual cash driver scenarios. Research only; not FCFF, FCFE or fair value."""
from datetime import date
from decimal import Decimal as D
from calendar import monthrange
from portfolio_engine.fundamentals.distribution_model import number

FIELDS=("revenue","operating_metric","cash_before_interest_tax","cash_interest_paid","cash_tax_net","ocf","cash_purchases","lease_principal")
POLICY="annual_cash_drivers_v1"
def fmt(x): return str(x.quantize(D("0.001")))
def check_close(a,b,tolerance=D("0.002")):
    if abs(a-b)>tolerance: raise ValueError("Cash bridge mismatch")
def clean(row):
    if set(row)!=set(FIELDS): raise ValueError("Missing or unexpected flow fields")
    v={k:number(row[k]) for k in FIELDS}
    if not all(x.is_finite() for x in v.values()): raise ValueError("Nonfinite")
    if v["revenue"]<=0 or v["operating_metric"]<=0: raise ValueError("Positive revenue and operating metric required")
    if any(v[k]<0 for k in ("cash_interest_paid","cash_purchases","lease_principal")): raise ValueError("Outflow sign")
    check_close(v["cash_before_interest_tax"]-v["cash_interest_paid"]-v["cash_tax_net"],v["ocf"])
    return v
def end_after_year(d):
    return date(d.year+1,d.month,monthrange(d.year+1,d.month)[1])
def annual_base(annual,prior,current,*,annual_end,prior_end,current_end):
    a,p,c=map(date.fromisoformat,(annual_end,prior_end,current_end))
    if (a.month,a.day)!=(12,31) or p.year!=a.year or c!=end_after_year(p) or p>=a or p.day!=monthrange(p.year,p.month)[1]:
        raise ValueError("Expected calendar-year annual and comparable interim flows")
    annual,prior,current=map(clean,(annual,prior,current))
    ttm=clean({k:annual[k]+current[k]-prior[k] for k in FIELDS})
    return annual,prior,current,ttm
def ratios(x):
    return {"operating_margin":x["operating_metric"]/x["revenue"],
            "pre_interest_tax_cash_conversion":x["cash_before_interest_tax"]/x["operating_metric"],
            "cash_interest_to_revenue":x["cash_interest_paid"]/x["revenue"],
            "cash_tax_to_revenue":x["cash_tax_net"]/x["revenue"],
            "cash_purchases_to_revenue":x["cash_purchases"]/x["revenue"],
            "lease_principal_to_revenue":x["lease_principal"]/x["revenue"]}
def actual(x):
    return {**{k:fmt(v) for k,v in x.items()},
        "ocf_less_cash_purchases":fmt(x["ocf"]-x["cash_purchases"]),
        "residual_after_lease":fmt(x["ocf"]-x["cash_purchases"]-x["lease_principal"])}
def scenarios(annual,prior,current,*,annual_end,prior_end,current_end,unit,operating_metric_name):
    if not unit or not operating_metric_name: raise ValueError("Metric basis required")
    annual,prior,current,ttm=annual_base(annual,prior,current,annual_end=annual_end,prior_end=prior_end,current_end=current_end)
    g=current["revenue"]/prior["revenue"]-1
    # Explicit research policy, not fitted probabilities or analyst consensus.
    growth={"downside":min(D(0),g)-abs(g)/2,"base":g/2,"upside":max(D(0),g)}
    if min(growth.values())<=-1: raise ValueError("Growth scenario outside model domain")
    a,b=ratios(annual),ratios(ttm)
    favorable={"operating_margin","pre_interest_tax_cash_conversion"}
    result=[]
    for name in ("downside","base","upside"):
        r={}
        for k in a:
            if name=="base": r[k]=b[k]
            elif (name=="upside")== (k in favorable): r[k]=max(a[k],b[k])
            else: r[k]=min(a[k],b[k])
        revenue=ttm["revenue"]*(1+growth[name])
        op=revenue*r["operating_margin"]
        pre=op*r["pre_interest_tax_cash_conversion"]
        interest=revenue*r["cash_interest_to_revenue"]
        tax=revenue*r["cash_tax_to_revenue"]
        purchases=revenue*r["cash_purchases_to_revenue"]
        lease=revenue*r["lease_principal_to_revenue"]
        ocf=pre-interest-tax
        vals={"revenue":revenue,"operating_metric":op,"cash_before_interest_tax":pre,
              "cash_interest_paid":interest,"cash_tax_net":tax,"ocf":ocf,"cash_purchases":purchases,"lease_principal":lease}
        result.append({"scenario":name,"growth_pct":fmt(growth[name]*100),"driver_ratios":{k:str(v) for k,v in r.items()},
          "projected":actual(vals),"probability":None,"fair_value":None})
    return {"policy":POLICY,"unit":unit,"operating_metric_name":operating_metric_name,
        "forecast_period_end":end_after_year(date.fromisoformat(current_end)).isoformat(),
        "basis_period_end":current_end,"observed_yoy_revenue_growth_pct":fmt(g*100),
        "actuals":{"annual":actual(annual),"prior_interim":actual(prior),"current_interim":actual(current),"ttm":actual(ttm)},
        "observed_annual_driver_ratios":{"annual":{k:str(v) for k,v in a.items()},"ttm":{k:str(v) for k,v in b.items()}},
        "scenarios":result,"forecast_status":"conditional_mechanical_projection_not_validated",
        "limitations":["Annual flows use FY + current interim - prior comparable interim, not annualized interim.",
          "Growth: downside = min(0, observed growth) - half its absolute value; base = half observed growth; upside = max(0, observed growth).",
          "Base driver ratios use TTM; favorable/adverse cases use extrema of overlapping FY and TTM annual observations, jointly stressed, not probability bounds.",
          "Cash interest and tax are revenue ratios, not a debt schedule, rate or statutory tax forecast.",
          "No independent macro, company guidance, refinancing, minority or capital allocation forecast. Cash residual is not FCFE or distributable cash."],
        "promotion_allowed":False,"fair_value":None,"investment_signal":None}
