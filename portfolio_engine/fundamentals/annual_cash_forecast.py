"""Adapt exact issuer workbook rows to shared annual cash scenario engine."""
import json
from hashlib import sha256
from pathlib import Path
from portfolio_engine.data.supplemental_workbook_evidence import SOURCES
from portfolio_engine.fundamentals.annual_cash_scenarios import scenarios,check_close,fmt
from portfolio_engine.fundamentals.distribution_model import number

EXPECTED_SHA="bb88a17a232c34f4e62df656f5ee6bc036512dbc30c1f5b256e7f8b3e69eb139"
PERIODS=("9m25","2025","9m26")
def sheet(source,name,header_row):
    found=[s for s in source["sheets"] if s["sheet"]==name]
    if len(found)!=1: raise ValueError("Sheet scope")
    rows={r["row"]:r["cells"] for r in found[0]["rows"]}
    h=rows[header_row]
    if h[1:3]!=["млрд руб.","RUB bln"]: raise ValueError("Unit scope")
    idx=[]
    for p in PERIODS:
        hits=[i for i,x in enumerate(h) if x.strip().lower()==p]
        if len(hits)!=1: raise ValueError("Period scope")
        idx+=hits
    def read(row,label):
        r=rows[row]
        if r[2].strip()!=label: raise ValueError("Row label mismatch")
        return [number(r[i]) for i in idx]
    return read
def build(source):
    if (source["ticker"],source["url"],source["sha256"],source["status"])!=("RTKM",SOURCES["RTKM"],EXPECTED_SHA,"candidate_workbook_rows"):
        raise ValueError("Unreviewed source bytes")
    pl,cf,non=sheet(source,"PL",3),sheet(source,"CF",3),sheet(source,"Non IFRS",2)
    revenue=pl(5,"Revenue"); op=pl(33,"OIBDA")
    check_close(revenue[0],number("602.324"));check_close(revenue[2],number("668.733"))
    check_close(op[0],number("235.782"));check_close(op[2],number("259.936"))
    pre=cf(24,"Cash generated from operations")
    interest=cf(25,"Interest paid"); tax=cf(27,"Income tax paid, net"); refund=cf(26,"Income tax refund")
    ocf=cf(28,"Net cash from operating activities")
    purchases=cf(31,"Purchase of PPE and intangible assets"); lease=cf(60,"Repayment of lease liabilities")
    if any(v>0 for v in interest+tax+purchases+lease) or any(v<0 for v in refund): raise ValueError("Unexpected cash flow sign")
    rows=[{"revenue":revenue[i],"operating_metric":op[i],"cash_before_interest_tax":pre[i],
        "cash_interest_paid":-interest[i],"cash_tax_net":-tax[i]-refund[i],"ocf":ocf[i],
        "cash_purchases":-purchases[i],"lease_principal":-lease[i]} for i in range(3)]
    result=scenarios(rows[1],rows[0],rows[2],annual_end="2025-12-31",prior_end="2025-09-30",current_end="2026-09-30",unit="billion RUB",operating_metric_name="issuer OIBDA (non-IFRS)")
    gross=non(37,"Gross debt")[2]; cash=non(38,"(-) Cash & cash equivalents")[2]
    other=non(39,"(-) Other financial assets")[2]; net=non(40,"Net debt (incl. lease liabilities)")[2]
    result.update({"ticker":"RTKM","source_url":source["url"],"source_sha256":source["sha256"],
       "source_status":"hash_bound_workbook_exact_period_label_and_cash_bridge_checked",
       "source_rows":{"PL":[5,33],"CF":[24,25,26,27,28,31,60],"Non IFRS":[37,38,39,40]},
       "debt_diagnostic":{"gross_debt":fmt(gross),"signed_cash":fmt(cash),"signed_other_assets":fmt(other),
           "reported_net_debt":fmt(net),"signed_bridge":fmt(gross+cash+other),
           "bridge_difference":fmt(gross+cash+other-net),"forecast_status":"withheld"},
       "basis_notes":["Use primary CF rows, not Non IFRS adjusted FCF components; FY cash figures differ by RUB 0.026bn.",
           "FY operating profit differs between PL and Non IFRS sheets; no operating profit projection.",
           "Net debt signed bridge does not reconcile as printed; do not silently invert asset sign. No debt schedule.",
           "Cash and debt inputs are not independently audited by this pipeline."]})
    return result
def partial_cash_base():
    from portfolio_engine.fundamentals.shared_cashflow_research import read,ttm,residual_sensitivity
    d,h=read("issuer_cash_capacity_evidence_2026_12_20.json")
    n=d["NVTK"]; a=n["annual"]; i=n["interim"]
    if (n["unit"],a["period_end"],i["period_end"],i["prior_period_end"])!=("million RUB","2025-12-31","2026-06-30","2025-06-30"): raise ValueError("NVTK scope")
    annual=(a["operating_cash_flow"],a["cash_capex"])
    current=(i["operating_cash_flow"],i["cash_capex"])
    prior=(i["prior_operating_cash_flow"],i["prior_cash_capex"])
    ocf,cap=ttm(annual,current,prior)
    return {"ticker":"NVTK","unit":n["unit"],"basis_period_end":i["period_end"],
      "source_urls":[a["source_url"],i["source_url"]],"ledger_sha256":h,"source_status":d["source_quality"],
      "ttm_cash_sensitivity":residual_sensitivity(ocf,cap),
      "forecast_status":"withheld_missing_annual_driver_inputs",
      "missing_inputs":["comparable revenue and operating metric","cash before interest and tax","cash interest and net tax","lease principal and accounting scope"],
      "promotion_allowed":False,"fair_value":None,"investment_signal":None}
from portfolio_engine.fundamentals.rual_annual_cash_base import build as rual_base

def main():
    raw=Path("supplemental_workbook_evidence.json").read_bytes()
    obj=json.loads(raw)
    if obj.get("research_only") is not True or obj.get("trading_enabled") is not False: raise ValueError("Research scope")
    sources=[r for r in obj["rows"] if r["ticker"]=="RTKM"]
    if len(sources)!=1: raise ValueError("Issuer scope")
    r=build(sources[0])
    out={"research_only":True,"trading_enabled":False,"source_evidence_sha256":sha256(raw).hexdigest(),
      "rows":[r,partial_cash_base(),rual_base()],"verified_forecasts":0,"verified_fair_values":0,"promotion_allowed":False}
    Path("annual_cash_forecast.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    for partial in out["rows"][1:]:
        print("ANNUAL_CASH_PARTIAL",json.dumps(partial,ensure_ascii=False),flush=True)
    print("ANNUAL_CASH_FORECAST",json.dumps(r,ensure_ascii=False),flush=True)
if __name__=="__main__": main()


def linked_forecast(card):
    """Use only the complete reviewed RTKM driver set; preserve partial inputs as gaps."""
    from .annual_cash_scenarios import FIELDS
    f=card.get("annual_cash_research")
    if not f or not f.get("scenarios"):
        return f
    if (card["ticker"]!="RTKM" or f["source_sha256"]!=EXPECTED_SHA or
            f["basis_period_end"]!="2026-09-30" or f["promotion_allowed"] is not False):
        raise ValueError("Unknown annual driver set")
    flows=[{k:f["actuals"][period][k] for k in FIELDS}
           for period in ("annual","prior_interim","current_interim")]
    result=scenarios(*flows,annual_end="2025-12-31",prior_end="2025-09-30",
                     current_end=f["basis_period_end"],unit=f["unit"],operating_metric_name=f["operating_metric_name"])
    if [v["projected"] for v in result["scenarios"]]!=[v["projected"] for v in f["scenarios"]]:
        raise ValueError("Forecast snapshot mismatch")
    return dict(f,scenarios=result["scenarios"])
