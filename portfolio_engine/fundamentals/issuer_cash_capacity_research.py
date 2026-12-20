"""Dated cash capacity references and shareholder payout policy, not cash-flow forecasts."""
import json
from datetime import datetime,date,timezone
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path

UNIVERSE={"MTSS","NVTK","PHOR","PLZL","YDEX","SBER","X5","GMKN"}
MISSING={
 "GMKN":"Full cash-flow statement, adjusted FCF bridge, FX and maintenance spending.",
 "MTSS":"Telecom/financial services cash split, debt service, leases and sources of payout funding.",
 "NVTK":"Joint venture distributions, non-controlling interests, net borrowing and sustainable capital spending.",
 "PHOR":"Primary report table review, full cash flows, debt maturities and working capital.",
 "PLZL":"Currency-consistent shareholder cash, development capex, debt and distributions.",
 "SBER":"Capital requirements, risk-weighted asset growth and distributable bank earnings.",
 "X5":"Cash flow with consistent lease scope, debt repayments, refinancing and minority interests.",
 "YDEX":"Standalone finance and nonfinance cash flows, regulatory capital and intercompany reconciliation."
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

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    h=sha256(raw).hexdigest()
    refresh=load("issuer_information_refresh.json")
    reverse=load("universe_reverse_cash_requirements.json")
    rules=load("issuer_rule_research.json")
    for d in (reverse,rules):
        if d["source_sha256"]!=h or d["observed_at"]!=refresh["observed_at"]:
            raise ValueError("Snapshot mismatch")
    rp=index(reverse["profiles"]); bp=index(refresh["profiles"])
    path=Path(__file__).with_name("issuer_cash_capacity_evidence_2026_12_20.json")
    ledger=load(path)
    now=datetime.now(timezone.utc)
    if date.fromisoformat(ledger["retrieved_date"])>now.date(): raise ValueError("Future source")
    v=ledger["NVTK"]; a=v["annual"]; i=v["interim"]
    if (v["unit"]!="million RUB" or a["period_end"]!="2025-12-31" or i["period_end"]!="2026-06-30"
        or i["prior_period_end"]!="2025-06-30" or not all(r["source_url"].startswith("https://www.novatek.ru/") for r in (a,i))):
        raise ValueError("Novatek scope mismatch")
    saved=bp["NVTK"]["baseline_financial_and_verified_event_evidence"]
    if saved["report_period_end"]!=i["period_end"]: raise ValueError("Novatek period mismatch")
    ttm={}
    for metric in ("operating_cash_flow","cash_capex"):
        v1=n(a[metric]); old=n(i["prior_"+metric]); cur=n(i[metric])
        if min(v1,old,cur)<=0: raise ValueError("Expected positive magnitude")
        ttm[metric]=(v1-old+cur)/1000
    # Match the saved comparable TTM inputs independently; no cash-flow claim upgrade from equality.
    saved_metrics=saved["financial_evidence"]["integrated_dossier"]["ttm"]["metrics"]
    for k,value in ttm.items():
        matches=[m for m in saved_metrics if m["metric"]==k and m["unit"]=="billion RUB"]
        if len(matches)!=1 or n(matches[0]["ttm"])!=value: raise ValueError("Novatek TTM discrepancy: "+k)
    nv={"kind":"reported_cashflow_arithmetic_not_fcfe","unit":"billion RUB","period_end":i["period_end"],
        "ttm_operating_cash_flow":str(ttm["operating_cash_flow"]),"ttm_cash_capex":str(ttm["cash_capex"]),
        "ttm_ocf_less_cash_capex":str(ttm["operating_cash_flow"]-ttm["cash_capex"]),
        "current_h1_ocf_less_cash_capex":str((n(i["operating_cash_flow"])-n(i["cash_capex"]))/1000),
        "prior_h1_ocf_less_cash_capex":str((n(i["prior_operating_cash_flow"])-n(i["prior_cash_capex"]))/1000),
        "reported_net_debt_at_h1_end":str(n(i["net_debt"])/1000),"source":v}
    m=ledger["MTSS"]; p=m["policy"]; b=m["buyback"]; d=m["dividend"]
    if any(not x["source_url"].startswith("https://ir.mts.ru/") for x in (p,b,d)):
        raise ValueError("MTS source mismatch")
    if n(p["dividend_share_pct"])+n(p["buyback_share_pct"])!=100: raise ValueError("Policy split mismatch")
    if n(b["open_market_maximum_billion_rub"])+n(b["direct_contracts_with_sistema_group_maximum_billion_rub"])!=n(b["approved_maximum_billion_rub"]):
        raise ValueError("Buyback split mismatch")
    target=n(p["minimum_target_total_capital_return_billion_rub"])
    mts={"kind":"stated_policy_targets_not_cash_capacity","unit":"billion RUB",
         "calendar_policy_start":p["start"],"calendar_policy_end":p["end"],
         "minimum_target_total":str(target),"dividend_component_at_minimum_target":str(target*n(p["dividend_share_pct"])/100),
         "buyback_component_at_minimum_target":str(target*n(p["buyback_share_pct"])/100),
         "approved_2027_buyback_ceiling":str(n(b["approved_maximum_billion_rub"])),
         "oibda_at_which_20pct_equals_minimum_target":str(target/(n(p["target_up_to_oibda_pct"])/100)),
         "recommended_dividend_status_as_retrieved":d["status"],"source":m}
    refs={"NVTK":nv,"MTSS":mts}
    rows=[]
    for t,p in sorted(rp.items()):
        central=[r for r in p["reference_rows"] if n(r["discount_rate_pct"])==D("22.56") and n(r["perpetual_nominal_growth_pct"])==D(6)]
        if len(central)>1: raise ValueError("Duplicate reference")
        rows.append({"ticker":t,"conditional_reverse_reference":central[0] if central else None,
            "dated_cash_or_policy_reference":refs.get(t),"missing_inputs":MISSING[t],
            "actual_sustainable_equity_cashflow":None,"coverage_ratio":None,"fair_value":None,
            "status":"noncomparable_reference_available" if t in refs else "cash_capacity_input_missing"})
    out={"research_only":True,"trading_enabled":False,"observed_at":refresh["observed_at"],
         "analysis_created_at":now.isoformat(),"source_sha256":h,"ledger_sha256":sha256(path.read_bytes()).hexdigest(),
         "reverse_report_sha256":sha256(Path("universe_reverse_cash_requirements.json").read_bytes()).hexdigest(),
         "source_evidence":ledger,"profiles":rows,"limitations":ledger["limitations"]}
    Path("issuer_cash_capacity_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Cash capacity evidence","Different cash-flow scopes are NOT interchangeable.",
      "## Novatek (RUB bn, TTM to 30 June 2026)", "Operating cash flow: "+nv["ttm_operating_cash_flow"],
      "Cash capex: "+nv["ttm_cash_capex"],"Arithmetic residual (not FCFE): "+nv["ttm_ocf_less_cash_capex"],
      "## MTS (2027-2028 policy)", "Minimum target capital return: "+mts["minimum_target_total"],
      "Dividend component at minimum target: "+mts["dividend_component_at_minimum_target"],
      "Authorized 2027 buyback ceiling: "+mts["approved_2027_buyback_ceiling"],
      "## Outstanding requirements"]+["- "+r["ticker"]+": "+r["missing_inputs"] for r in rows]
    lines+=["","## Limitations"]+["- "+v for v in ledger["limitations"]]
    Path("issuer_cash_capacity_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("NVTK_TTM_CASH_REFERENCE",json.dumps({k:v for k,v in nv.items() if k!="source"}))
    print("MTSS_CAPITAL_RETURN_REFERENCE",json.dumps({k:v for k,v in mts.items() if k!="source"}))
    print("CASH_CAPACITY_COVERAGE",len(rows),len(refs),0)
if __name__=="__main__":
    main()
