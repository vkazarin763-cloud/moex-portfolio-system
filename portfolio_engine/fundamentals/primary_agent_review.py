"""One-issuer research pilot: reviewed public primary metrics -> hypothesis -> critique.

No Finam material, account data, investment recommendation or trading.
Run on demand, not on every unchanged daily observation.
"""
from pathlib import Path
from hashlib import sha256
from datetime import datetime,timezone
import json
import requests
from portfolio_engine.fundamentals import primary_cashflow_refresh as primary
from portfolio_engine.fundamentals import issuer_analyst_research as author
from portfolio_engine.fundamentals import multi_agent_research as review
from portfolio_engine.fundamentals.distribution_model import number

def packet(refresh):
    if refresh.get("status")!="reverified_unchanged_source_recalculated" or not refresh.get("model"):
        raise ValueError("Primary source not reverified")
    raw=primary.LEDGER.read_bytes()
    if sha256(raw).hexdigest()!=refresh["ledger_sha256"]:
        raise ValueError("Ledger changed")
    ledger=json.loads(raw)
    m=refresh["model"]
    if m["source_sha256"]!=ledger["source_sha256"] or m["ticker"]!="MTSS":
        raise ValueError("Primary lineage mismatch")
    v=ledger["metrics"]
    def val(metric,side): return number(v[metric][side])
    def pair(metric):
        return {s:str(val(metric,s)) for s in ("current","prior")}
    purchases={s:-(val("ppe",s)+val("intangibles_ex_4g",s)) for s in ("current","prior")}
    residual={s:val("ocf",s)-purchases[s] for s in purchases}
    if any(p<0 for p in purchases.values()) or primary.fmt(residual["current"])!=m["current_residual"] or primary.fmt(residual["prior"])!=m["prior_residual"]:
        raise ValueError("Residual bridge mismatch")
    # Mechanical decomposition, not causal attribution or standalone telecom cash flow.
    bank_delta=val("bank_loans_change","current")-val("bank_loans_change","prior")
    total_delta=residual["current"]-residual["prior"]
    def fact(i,metric,data):
        return {"id":i,"type":"financial","status":"exact_primary_workbook_reverified",
                "data":{"metric":metric,"unit":m["unit"],"period_end":m["period_end"],
                        "prior_period_end":m["prior_period_end"],**data}}
    facts=[fact("A","consolidated_operating_cash_flow",pair("ocf")),
           fact("B","purchase_outflows_PPE_intangibles_excluding_4G_licenses",{s:str(x) for s,x in purchases.items()}),
           fact("C","selected_cash_residual",{s:str(x) for s,x in residual.items()}),
           fact("D","operating_bank_loans_change_signed",pair("bank_loans_change")),
           fact("E","residual_change_mechanical_bridge",{"total_change":str(total_delta),"bank_loan_line_change":str(bank_delta),"other_net_change":str(total_delta-bank_delta)}),
           fact("F","lease_principal_signed",pair("lease_principal"))]
    return {"ticker":"MTSS","facts":facts,"limitations":m["scope_limitations"]+[
        "One dated unaudited consolidated workbook; no new reporting period. Cash residual is not FCFE or actual shareholder distributions.",
        "A bank-loan line change is a mechanical contribution, not a proven economic cause. Do not equate group results with standalone telecom.",
        "No news or market/account data supplied. Hypotheses must stay conditional.",
        "Use words only in hypothesis and check: no digits, including network generation labels, dates, quarter numbers or evidence IDs. IDs belong exclusively in evidence_ids.",
        "PPE purchases are investing cash flows and lease principal is financing cash flow; neither directly explains a decline in operating cash flow. Negative selected residual alone does not establish a liquidity deficit."]}

def deterministic_review(p):
    facts={f["id"]:f["data"] for f in p["facts"]}
    a,b,c,d,e,f=(facts[k] for k in "ABCDEF")
    for side in ("current","prior"):
        if number(a[side])-number(b[side])!=number(c[side]):
            raise ValueError("Cash residual identity failed")
    delta=number(c["current"])-number(c["prior"])
    bank=number(d["current"])-number(d["prior"])
    if delta!=number(e["total_change"]) or bank!=number(e["bank_loan_line_change"]) or delta-bank!=number(e["other_net_change"]):
        raise ValueError("Cash bridge identity failed")
    return {"status":"arithmetic_reconciled_not_economic_verification",
            "unit":a["unit"],"ocf_change":str(number(a["current"])-number(a["prior"])),
            "purchase_outflow_change":str(number(b["current"])-number(b["prior"])),
            "residual_change":str(delta),"bank_loan_line_change":str(bank),
            "other_net_change":str(delta-bank),
            "lease_principal_excluded_from_residual":True,
            "economic_effect_verified":False}

def main():
    refresh=primary.build()
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
         "primary_status":refresh["status"],"source_sha256":refresh.get("observed_source_sha256"),
         "source_url":refresh["source_url"],"ledger_sha256":refresh["ledger_sha256"],
         "status":"withheld","author":None,"critique":[],"critic_status":"not_run","failures":[],
         "fair_value":None,"investment_signal":None,"portfolio_allocation":None}
    try:
        p=packet(refresh)
        out["evidence"]=p
        out["deterministic_review"]=deterministic_review(p)
        print("PRIMARY_ARITHMETIC_REVIEW",json.dumps(out["deterministic_review"]),flush=True)
        for provider in ("groq","gigachat"):
            try:
                hypotheses,model=author.call([p],provider)
                out["author"]={"provider":provider,"model":model,"review":hypotheses[0]}
                out["status"]="conditional_hypotheses_only"
                break
            except author.ProviderModeration:
                out["failures"].append({"provider":provider,"stage":"moderation_deferred"})
                break
            except (author.ProviderRateLimit,author.ProviderFailure,ValueError,TypeError,KeyError,IndexError,AttributeError,requests.RequestException) as e:
                out["failures"].append({"provider":provider,"stage":type(e).__name__})
        if out["author"] and out["author"]["provider"]=="groq":
            items=review.critique_input([{"ticker":"MTSS","evidence":p,"review":out["author"]["review"]}])
            try:
                out["critique"],out["critic_status"]=review.critic(items)
                if out["critic_status"]=="completed" and len(out["critique"])==len(items):
                    out["status"]="independently_reviewed_conditional_hypotheses"
            except (ValueError,TypeError,KeyError,IndexError,AttributeError,requests.RequestException) as e:
                out["critic_status"]="failed_"+type(e).__name__
        elif out["author"]:
            out["critic_status"]="different_provider_critic_not_available"
    except (ValueError,TypeError,KeyError,IndexError,AttributeError) as e:
        out["failures"].append({"stage":type(e).__name__})
    out["limitations"]=["Maximum two inference requests, using existing provider configuration. No automatic retries or moderation fallback.",
                        "Independent review means different model provider, not confirmation of causal mechanism.",
                        "No financial baseline updates or investment decisions. Same-period reanalysis pilot only."]
    Path("primary_agent_review.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("PRIMARY_AGENT_STATUS",out["status"],out["primary_status"],out["critic_status"],flush=True)
    if out["author"]: print("PRIMARY_AGENT_HYPOTHESES",json.dumps(out["author"],ensure_ascii=False),flush=True)
    if out["critique"]: print("PRIMARY_AGENT_CRITIQUE",json.dumps(out["critique"],ensure_ascii=False),flush=True)
    print("PRIMARY_AGENT_FAILURES",json.dumps(out["failures"]),flush=True)
    if out["status"]!="independently_reviewed_conditional_hypotheses": raise SystemExit("Independent research review incomplete")
if __name__=="__main__": main()
