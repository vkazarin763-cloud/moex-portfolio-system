"""Assemble source-linked issuer research dossiers; no ranking or allocation."""
import json
from pathlib import Path
from hashlib import sha256
from decimal import Decimal

UNIVERSE={"MTSS","NVTK","PHOR","PLZL","YDEX","SBER","X5","GMKN"}

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Non-research input")
    return d

def index(rows):
    out={p["ticker"]:p for p in rows}
    if set(out)!=UNIVERSE or len(rows)!=len(out): raise ValueError("Issuer coverage mismatch")
    return out

def x5_bridge(rules):
    evidence=rules["evidence"]
    names=["operating_profit_ifrs16","net_finance_expense_ifrs16","net_income_ifrs16"]
    selected={}
    for name in names:
        matches=[e for e in evidence.values() if e["ticker"]=="X5" and e["data"].get("metric")==name
                 and e.get("source_quality_override")=="primary_pdf_layout_text_matched_visual_review_pending"]
        if len(matches)!=1: return {"status":"source_review_required"}
        e=matches[0]
        if e["data"]["unit"]!="million RUB" or e["data"]["period_end"]!="2026-09-30":
            return {"status":"period_or_unit_mismatch"}
        m=e["primary_source_comparison"]["metric_evidence"]
        if m["basis"]!="IFRS16" or Decimal(str(m["value"]))!=Decimal(str(e["data"]["value"])) or Decimal(str(m["prior"]))!=Decimal(str(e["data"]["prior"])):
            return {"status":"source_review_required"}
        selected[name]=e
    def val(name,field): return Decimal(str(selected[name]["data"][field]))
    op=val(names[0],"value"); op_prior=val(names[0],"prior")
    expense=val(names[1],"value"); expense_prior=val(names[1],"prior")
    profit=val(names[2],"value"); profit_prior=val(names[2],"prior")
    residual=profit-op+expense
    residual_prior=profit_prior-op_prior+expense_prior
    bridge={"operating_profit_change":str(op-op_prior),
            "net_finance_expense_contribution":str(-(expense-expense_prior)),
            "all_other_net_items_change":str(residual-residual_prior),
            "net_income_change":str(profit-profit_prior)}
    if sum(Decimal(bridge[k]) for k in list(bridge)[:3])!=Decimal(bridge["net_income_change"]):
        raise ValueError("Bridge arithmetic")
    scenarios=[]
    # Static nine-month arithmetic sensitivities, no assumed probabilities, no extrapolation.
    for name,op_multiplier,expense_multiplier in [
        ("lower_operating_profit_higher_finance_cost","0.95","1.10"),
        ("unchanged_inputs","1","1"),
        ("higher_operating_profit_lower_finance_cost","1.05","0.90")]:
        result=op*Decimal(op_multiplier)-expense*Decimal(expense_multiplier)+residual
        scenarios.append({"label":name,"operating_profit_multiplier":op_multiplier,
                          "net_finance_expense_multiplier":expense_multiplier,
                          "other_net_items_held_constant":str(residual),
                          "illustrative_net_income_million_rub":str(result)})
    return {"status":"arithmetic_bridge_primary_text_visual_review_pending","period_end":"2026-09-30",
            "comparison_period_end":"2025-09-30","unit":"million RUB","basis":"IFRS16",
            "bridge":bridge,"scenarios":scenarios,"evidence_ids":[e["id"] for e in selected.values()],
            "limitations":["The residual is all remaining net items, not a causal explanation.",
                "Illustrative +/-5% operating profit and +/-10% finance expense are author-selected, not calibrated or predicted.",
                "No tax feedback, new financing assumptions, fair value, price forecast or investment action."]}

def main():
    refresh=load("issuer_information_refresh.json")
    raw=Path("issuer_information_refresh.json").read_bytes()
    h=sha256(raw).hexdigest()
    rules=load("issuer_rule_research.json")
    valuation=load("issuer_valuation_research.json")
    sector=load("issuer_sector_context.json")
    for d in (rules,valuation,sector):
        if d["observed_at"]!=refresh["observed_at"]: raise ValueError("Snapshot date mismatch")
    for d in (rules,valuation):
        if d["source_sha256"]!=h: raise ValueError("Snapshot identity mismatch")
    if sector.get("source_sha256") not in (None,h): raise ValueError("Sector source mismatch")
    baseline=index(refresh["profiles"])
    rmap=index(rules["reviews"]); vmap=index(valuation["profiles"])
    if {r["ticker"] for r in sector["rows"]}!=UNIVERSE: raise ValueError("Sector coverage mismatch")
    dossiers=[]
    for t in sorted(UNIVERSE):
        b=baseline[t]; rr=rmap[t]; vv=vmap[t]
        channels=[r for r in sector["rows"] if r["ticker"]==t]
        hypotheses=rr["hypotheses"]
        refs=set(eid for hypo in hypotheses for eid in hypo["evidence_ids"])
        evidence={eid:rules["evidence"][eid] for eid in sorted(refs)}
        if any(e["ticker"]!=t for e in evidence.values()): raise ValueError("Cross-issuer evidence")
        # Never treat archived flags or identity matches as independent verification.
        pending_news=[{"identity":r["identity"],"title":r["title"],"published_at":r["published_at"],
                       "status":"primary_verification_pending"}
                      for r in b["news_candidates"]
                      if r["review_status"]!="excluded_distinct_legal_issuer"]
        missing=[r["factor"] for r in channels if r["observation"] is None]
        pending_metrics=[e["data"].get("metric") for e in evidence.values()
                         if any(w in e.get("source_quality_override",e["status"]).lower()
                                for w in ("pending","preliminary","discrepancy","unverified"))]
        dossier={"ticker":t,"financial_period_end":b["baseline_financial_and_verified_event_evidence"]["report_period_end"],
                 "hypotheses":hypotheses,"referenced_evidence":evidence,"sector_context":channels,
                 "valuation":vv,"news_pending":pending_news,
                 "archived_events_primary_verification_pending":len(b["baseline_financial_and_verified_event_evidence"]["corporate_events"]),
                 "open_questions":{"sector_factors":missing,"financial_metrics":pending_metrics,
                                   "valuation_withheld":[{"metric":r["metric"],"reason":r.get("reason")}
                                                         for r in vv["ratios"] if r["ratio"] is None],
                                   "market_cap_verified":False,"fair_value_estimated":False},
                 "economic_effect_verified":False}
        if t=="X5": dossier["earnings_bridge_and_sensitivity"]=x5_bridge(rules)
        dossiers.append(dossier)
        print("DOSSIER_PROFILE",t,json.dumps({"hypotheses":len(hypotheses),"sector_observed":len(channels)-len(missing),
              "sector_total":len(channels),"ratios":sum(r["ratio"] is not None for r in vv["ratios"]),
              "primary_metrics_pending":len(pending_metrics),"news_pending":len(pending_news)},ensure_ascii=False))
    result={"research_only":True,"trading_enabled":False,"observed_at":refresh["observed_at"],
            "source_sha256":h,"baseline_as_of":refresh["baseline_as_of"],
            "collection_complete":refresh["collection_complete"],"dossiers":dossiers,
            "limitations":["Dossiers consolidate research, not portfolio actions or recommendations.",
                           "No historical testing, fitted parameters, rankings, allocations or live orders.",
                           "All economic mechanisms are hypotheses; archived corporate event claims remain pending.",
                           "Source comparison is not equivalent to independent verification of issuer accounting."]}
    Path("issuer_research_dossiers.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Issuer research dossiers","Snapshot: "+result["observed_at"],"## Coverage",
           "| Issuer | Hypotheses | Sector observations | Descriptive ratios | Pending news |","|---|---:|---:|---:|---:|"]
    for p in dossiers:
        lines.append("| "+p["ticker"]+" | "+str(len(p["hypotheses"]))+" | "+
                     str(sum(r["observation"] is not None for r in p["sector_context"]))+"/"+str(len(p["sector_context"]))+" | "+
                     str(sum(r["ratio"] is not None for r in p["valuation"]["ratios"]))+" | "+str(len(p["news_pending"]))+" |")
    for p in dossiers:
        lines+=["","## "+p["ticker"],"Reporting period: "+p["financial_period_end"]]
        for hypo in p["hypotheses"]:
            if hypo.get("hypothesis"): lines+=["- "+hypo["hypothesis"],"  - Next disclosure: "+hypo["check"]]
        lines.append("Unobserved sector factors: "+(", ".join(p["open_questions"]["sector_factors"]) or "none in defined map"))
        if p.get("earnings_bridge_and_sensitivity"):
            lines.append("Earnings bridge: "+json.dumps(p["earnings_bridge_and_sensitivity"],ensure_ascii=False))
    lines+=["","## Limitations"]+["- "+s for s in result["limitations"]]
    Path("issuer_research_dossiers.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("DOSSIER_COVERAGE",len(dossiers),sum(len(p["hypotheses"]) for p in dossiers),
          sum(sum(r["ratio"] is not None for r in p["valuation"]["ratios"]) for p in dossiers))
    print("X5_EARNINGS_BRIDGE",json.dumps(next(p["earnings_bridge_and_sensitivity"] for p in dossiers if p["ticker"]=="X5"),ensure_ascii=False))
if __name__=="__main__":
    main()
