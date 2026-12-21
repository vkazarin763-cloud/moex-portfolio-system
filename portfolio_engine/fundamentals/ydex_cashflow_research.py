"""Yandex cash flow and debt scope reconciliation from a dated primary release."""
from decimal import Decimal as D
from datetime import datetime,date,timezone
from hashlib import sha256
from pathlib import Path
import json

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only source required")
    return d

def n(v):
    x=D(str(v))
    if not x.is_finite(): raise ValueError("Nonfinite input")
    return x

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    h=sha256(raw).hexdigest()
    refresh=load("issuer_information_refresh.json")
    capital=load("ydex_capital_research.json")
    forward=load("ydex_forward_operating_research.json")
    for d in (capital,forward):
        if d["source_sha256"]!=h or d["observed_at"]!=refresh["observed_at"] or d["ticker"]!="YDEX":
            raise ValueError("Snapshot mismatch")
    if forward["capital_report_sha256"]!=sha256(Path("ydex_capital_research.json").read_bytes()).hexdigest():
        raise ValueError("Capital report mismatch")
    path=Path(__file__).with_name("ydex_cashflow_evidence_2026_12_20.json")
    ledger=load(path)
    now=datetime.now(timezone.utc)
    if date.fromisoformat(ledger["retrieved_date"])>now.date(): raise ValueError("Future source")
    if (ledger["ticker"]!="YDEX" or ledger["unit"]!="billion RUB" or ledger["period_end"]!="2026-09-30"
        or ledger["comparison_period_end"]!="2025-09-30" or capital["ttm_period_end"]!=ledger["period_end"]
        or ledger["debt"]["as_of"]!=ledger["period_end"]
        or ledger["source_url"]!=forward["source_evidence"]["source_url"]):
        raise ValueError("Scope mismatch")
    bridge={}
    cash=forward["source_evidence"]["cash"]
    for period,prefix in (("current",""),("prior","prior_")):
        r={k:n(v) for k,v in ledger["cashflow"][period].items()}
        if r["ocf"]!=n(cash[prefix+"ocf"]) or r["ppe_intangible_purchase"]!=n(cash[prefix+"ppe_and_intangible_purchase"]):
            raise ValueError("Cash flow source disagreement")
        if any(r[k]<0 for k in ("ppe_intangible_purchase","lease_principal_paid","dividends_paid","buybacks","disposal_proceeds_net_of_cash")):
            raise ValueError("Invalid outflow magnitude")
        two_lines=r["customer_loans_change"]+r["customer_deposits_and_other_financial_liabilities_change"]
        residual=r["ocf"]-r["ppe_intangible_purchase"]
        bridge[period]={
          "ocf":r["ocf"],"ppe_intangible_purchase":r["ppe_intangible_purchase"],
          "two_financial_services_lines_net_contribution":two_lines,
          "ocf_less_ppe_intangible_purchase":residual,
          "same_residual_excluding_two_specified_lines":residual-two_lines,
          "same_residual_excluding_two_lines_and_lease_principal":residual-two_lines-r["lease_principal_paid"],
          "lease_principal_paid":r["lease_principal_paid"],"dividends_paid":r["dividends_paid"],
          "buybacks":r["buybacks"],"disposal_proceeds_net_of_cash":r["disposal_proceeds_net_of_cash"]}
    delta={k:bridge["current"][k]-bridge["prior"][k] for k in bridge["current"]}
    if delta["ocf_less_ppe_intangible_purchase"]!=delta["two_financial_services_lines_net_contribution"]+delta["same_residual_excluding_two_specified_lines"]:
        raise ValueError("Cash flow change reconciliation")
    d={k:n(v) for k,v in ledger["debt"].items() if k!="as_of"}
    debt=d["long_term_debt"]+d["short_term_debt"]
    leases=d["long_term_lease_liabilities"]+d["short_term_lease_liabilities"]
    cash_balance=d["cash_and_equivalents_and_short_term_deposits"]
    adj=debt+d["issuer_adjusted_lease_component"]-cash_balance
    if adj!=d["issuer_adjusted_net_debt"] or not 0<=d["issuer_adjusted_lease_component"]<=leases:
        raise ValueError("Adjusted net debt reconciliation")
    debt_bridge={"as_of":ledger["debt"]["as_of"],"borrowings":str(debt),"all_lease_liabilities":str(leases),
      "cash_and_equivalents_and_short_term_deposits":str(cash_balance),
      "issuer_adjusted_net_debt":str(adj),
      "borrowings_plus_all_leases_less_cash_arithmetic":str(debt+leases-cash_balance),
      "difference_due_to_other_lease_liabilities":str(leases-d["issuer_adjusted_lease_component"]),
      "customer_deposits_and_other_financial_liabilities_separate":str(d["long_term_customer_deposits_and_other_financial_liabilities"]+d["short_term_customer_deposits_and_other_financial_liabilities"]),
      "verified_enterprise_value":None}
    out={"research_only":True,"trading_enabled":False,"ticker":"YDEX","observed_at":refresh["observed_at"],
      "analysis_created_at":now.isoformat(),"source_sha256":h,"ledger_sha256":sha256(path.read_bytes()).hexdigest(),
      "source_evidence":ledger,"status":"dated_cashflow_scope_reconciliation_not_valuation",
      "cashflow_bridge":{period:{k:str(v) for k,v in rows.items()} for period,rows in bridge.items()},
      "change_vs_prior":{k:str(v) for k,v in delta.items()},"debt_bridge":debt_bridge,
      "limitations":ledger["limitations"]+["Reported operating cash flow already includes paid interest and taxes; the arithmetic residual is not FCFF.",
        "Lease principal is separately classified in financing cash flows; no duplication of operating lease costs in the residual.",
        "No fair value or return estimate; no orders."]}
    Path("ydex_cashflow_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Yandex cash flow scope reconciliation","Source: "+ledger["source_url"],
      "Amounts in RUB bn, nine-month periods.","| Metric | 2026 | 2025 | Change |","|---|---:|---:|---:|"]
    for k in bridge["current"]:
        lines.append("| "+k+" | "+str(bridge["current"][k])+" | "+str(bridge["prior"][k])+" | "+str(delta[k])+" |")
    lines+=["","## Debt scope",""]
    lines += ["- "+k+": "+str(v) for k,v in debt_bridge.items()]
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("ydex_cashflow_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("YDEX_CASHFLOW_BRIDGE",json.dumps(out["cashflow_bridge"]))
    print("YDEX_DEBT_BRIDGE",json.dumps(debt_bridge))
    print("YDEX_CASHFLOW_COVERAGE",len(bridge),len(debt_bridge))
if __name__=="__main__":
    main()
