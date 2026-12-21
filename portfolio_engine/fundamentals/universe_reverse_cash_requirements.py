"""Common reverse steady-state cash requirements; not a fair-value model."""
import json
from datetime import datetime,date,timezone
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from portfolio_engine.fundamentals.issuer_valuation_research import issued_value

UNIVERSE={"MTSS","NVTK","PHOR","PLZL","YDEX","SBER","X5","GMKN"}
SCOPE={
 "SBER":"Distributable equity cash only after regulatory capital requirements and growth reinvestment; not bank EBITDA or OCF.",
 "YDEX":"Consolidated equity distributions require separate financial and nonfinancial cash-flow reconciliation.",
 "MTSS":"Separate banking/financial services, leases, minority interests and corporate debt service.",
 "X5":"Reconcile lease principal, IFRS16 scope, tax, investment, debt and financial subsidiaries.",
 "NVTK":"Equity cash in RUB requires currency, joint venture distributions, capital spending and export constraints.",
 "PHOR":"Equity cash requires fertilizer prices, cash costs, capex, refinancing, taxes and primary report verification.",
 "PLZL":"RUB shareholder cash requires consistent FX assumptions, mining costs, investment, tax and dividend restrictions.",
 "GMKN":"RUB shareholder cash requires consistent FX, metals revenue, maintenance capex, debt and full accounting scope."
}

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only input")
    return d

def index(rows):
    out={p["ticker"]:p for p in rows}
    if set(out)!=UNIVERSE or len(out)!=len(rows): raise ValueError("Universe mismatch")
    return out

def n(v):
    x=D(str(v))
    if not x.is_finite(): raise ValueError("Nonfinite input")
    return x

def fmt(v):
    return str(v.quantize(D(".01")))

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    h=sha256(raw).hexdigest()
    refresh=load("issuer_information_refresh.json")
    valuation=load("issuer_valuation_research.json")
    observed=datetime.fromisoformat(refresh["observed_at"])
    if valuation["source_sha256"]!=h or valuation["observed_at"]!=refresh["observed_at"]:
        raise ValueError("Valuation snapshot mismatch")
    # Reuse the already recorded dated official CBR reference, not a live yield.
    path=Path(__file__).with_name("ydex_valuation_reference_2026_12_20.json")
    ledger=load(path)
    now=datetime.now(timezone.utc)
    if date.fromisoformat(ledger["retrieved_date"])>now.date(): raise ValueError("Future source")
    rates=ledger["rates"]; a=ledger["assumptions"]
    age=(observed.date()-date.fromisoformat(rates["effective_date"])).days
    if not 0<=age<=7 or rates["source_url"]!="https://www.cbr.ru/hd_base/zcyc_params/" or rates["unit"]!="percent per annum":
        raise ValueError("Dated yield reference unavailable or outside seven-day window")
    benchmark=n(rates["zero_coupon_yields"][str(a["benchmark_maturity_years"])])
    premiums=[n(v) for v in a["equity_risk_premium_pp"]]
    growths=[n(v) for v in a["perpetual_nominal_growth_pct"]]
    if len(set(premiums))!=3 or len(set(growths))!=3 or min(premiums)<=0:
        raise ValueError("Invalid assumption grid")
    vp=index(valuation["profiles"]); rp=index(refresh["profiles"])
    profiles=[]
    for ticker,p in sorted(vp.items()):
        value,classes,status=issued_value(rp[ticker],observed)
        entry={"ticker":ticker,"market_status":status,"classes":classes,"scope_limitation":SCOPE[ticker],
               "verified_market_cap_rub":None,"fair_value":None,"actual_sustainable_equity_cashflow":None,
               "reference_rows":[]}
        if value is not None and (p["issued_value_rub"] is None or value!=n(p["issued_value_rub"]) or classes!=p["classes"]):
            raise ValueError("Issued-share-value reconciliation failed: "+ticker)
        if value is None:
            entry["status"]="withheld_market_reference_unavailable"
        else:
            entry["status"]="conditional_cash_requirement_not_fair_value"
            equity=value/D(1000000000)
            entry["issued_share_value_billion_rub"]=str(equity)
            for premium in premiums:
                for growth in growths:
                    rate=benchmark+premium
                    if not 0<=growth<rate<100: raise ValueError("Invalid steady-state assumptions")
                    # All amounts nominal RUB equity scope, including exporters.
                    required=equity*(rate-growth)/100
                    entry["reference_rows"].append({"discount_rate_pct":str(rate),"perpetual_nominal_growth_pct":str(growth),
                        "required_next_year_sustainable_equity_cashflow_billion_rub":fmt(required)})
        profiles.append(entry)
        middle=[r for r in entry["reference_rows"] if n(r["discount_rate_pct"])==benchmark+D(5) and n(r["perpetual_nominal_growth_pct"])==D(6)]
        print("UNIVERSE_REVERSE_ROW",ticker,json.dumps({"status":entry["status"],"issued_share_value_billion_rub":entry.get("issued_share_value_billion_rub"),
               "central_assumptions":middle[0] if len(middle)==1 else None}))
    out={"research_only":True,"trading_enabled":False,"observed_at":refresh["observed_at"],
         "analysis_created_at":now.isoformat(),"source_sha256":h,"valuation_report_sha256":sha256(Path("issuer_valuation_research.json").read_bytes()).hexdigest(),
         "reference_ledger_sha256":sha256(path.read_bytes()).hexdigest(),"rate_reference":rates,"assumptions":a,
         "profiles":profiles,"limitations":["Reference is issued-share value, not verified market capitalization; share class counts may contain treasury shares or miss other rights.",
           "Illustrative common discount/growth grid is not issuer-specific cost of equity or a ranking.",
           "Reverse Gordon identity assumes perpetual steady-state growth starting next year, not a multi-stage forecast.",
           "Requirements are nominal RUB sustainable equity cash, not EBITDA, accounting profit, corporate OCF, or forecast dividends.",
           "No comparison of cash requirements to earnings without consistent cash-flow scope; no upside, fair value, allocations or orders."]}
    Path("universe_reverse_cash_requirements.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Universe reverse steady-state cash requirements","Snapshot: "+out["observed_at"],
           "Dated CBR reference: "+rates["effective_date"],"Amounts in RUB billion per year; conditional requirements only.",
           "| Issuer | Issued share value | Discount rate | Perpetual growth | Required equity cash flow |","|---|---:|---:|---:|---:|"]
    for p in profiles:
        if not p["reference_rows"]: lines.append("| "+p["ticker"]+" | withheld | — | — | — |")
        for r in p["reference_rows"]:
            lines.append("| "+" | ".join([p["ticker"],fmt(n(p["issued_share_value_billion_rub"])),r["discount_rate_pct"],r["perpetual_nominal_growth_pct"],r["required_next_year_sustainable_equity_cashflow_billion_rub"]])+" |")
    lines+=["","## Scope limits"]+["- "+p["ticker"]+": "+p["scope_limitation"] for p in profiles]
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("universe_reverse_cash_requirements.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("UNIVERSE_REVERSE_COVERAGE",len(profiles),sum(bool(p["reference_rows"]) for p in profiles),sum(len(p["reference_rows"]) for p in profiles),0)
if __name__=="__main__":
    main()
