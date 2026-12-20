"""One read-only research packet across the current source snapshots."""
import json
from collections import Counter
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from decimal import Decimal as D

FILES={"coverage":"unified_fundamental_coverage.json","sector":"mass_sector_research.json","agents":"multi_agent_research.json","gate":"research_evidence_gate.json","ras_cash":"mass_ras_cashflow_research.json","cash":"shared_cashflow_research.json","equity":"conditional_equity_summary.json","mtss":"mtss_conditional_equity_research.json"}
def read():
    docs={}; hashes={}
    for k,path in FILES.items():
        raw=Path(path).read_bytes(); d=json.loads(raw)
        if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Nonresearch input "+k)
        docs[k]=d; hashes[k]=sha256(raw).hexdigest()
    d=docs; h=hashes
    if d["sector"]["unified_sha256"]!=h["coverage"] or d["agents"]["sources"]["unified"]!=h["coverage"] or d["agents"]["sources"]["sector"]!=h["sector"]: raise ValueError("Agent lineage mismatch")
    if d["gate"]["source_sha256"]["sector"]!=h["sector"] or d["gate"]["source_sha256"]["multi_agent"]!=h["agents"]: raise ValueError("Gate lineage mismatch")
    if d["ras_cash"]["source_sha256"]["profiles"]!=d["sector"]["profiles_sha256"] or d["gate"]["source_sha256"]["profiles"]!=d["sector"]["profiles_sha256"]: raise ValueError("RAS lineage mismatch")
    if d["equity"]["source_sha256"]!=d["mtss"]["source_sha256"] or d["equity"]["observed_at"]!=d["mtss"]["observed_at"]: raise ValueError("Equity snapshot mismatch")
    return d,h

def index(rows,key):
    result={r[key]:r for r in rows}
    if len(result)!=len(rows): raise ValueError("Duplicate "+key)
    return result

def main():
    d,h=read()
    u=index(d["coverage"]["rows"],"issuer_key")
    s=index(d["sector"]["rows"],"issuer_key")
    a=index(d["agents"]["rows"],"issuer_key")
    g=index(d["gate"]["rows"],"issuer_key")
    rc=index(d["ras_cash"]["rows"],"issuer_key")
    if any(set(z)!=set(u) for z in (s,a,g,rc)): raise ValueError("Market coverage mismatch")
    cash=index(d["cash"]["rows"],"ticker")
    equity=index(d["equity"]["profiles"],"ticker")
    m=d["mtss"]
    if m["ticker"]!="MTSS" or m["fair_value"] is not None or "MTSS" in equity: raise ValueError("MTS model mismatch")
    equity["MTSS"]={"ticker":"MTSS","model_status":m["status"],"scenarios":[{"scenario":x["scenario"]["id"],"conditional_rub_per_share":x["conditional_value_per_issued_share_rub"]} for x in m["scenarios"]],"fair_value":None,"scope_limit":"Hypothetical dividend continuation; cash coverage and group scope unresolved."}
    lookup={t:k for k,r in u.items() for t in r["tickers"]}
    if len(lookup)!=sum(len(r["tickers"]) for r in u.values()) or not (set(cash)|set(equity))<=set(lookup): raise ValueError("Unmapped or ambiguous ticker")
    gates=index(d["gate"]["hypothesis_gates"],"id")
    rows=[]
    for k,r in u.items():
        if any(z[k]["tickers"]!=r["tickers"] for z in (s,a,g,rc)): raise ValueError("Issuer mismatch")
        t=r["tickers"]
        cv=[cash[x] for x in t if x in cash and "current_residual" in cash[x]]
        ev=[equity[x] for x in t if x in equity]
        if len(cv)>1 or len(ev)>1 or any(x.get("fair_value") is not None for x in cv+ev): raise ValueError("Model scope conflict")
        checks=[v for ident,v in gates.items() if ident.split(":")[0] in t]
        route=r["route"]
        # Priority is research workflow, never investment merit.
        if r["baseline_period_end"]: next_action="refresh_primary_group_evidence_and_resolve_model_scope"
        elif route in ("verify_finam_report_lead","verify_saved_or_index_source"): next_action="obtain_and_review_primary_group_report"
        elif route=="ras_preliminary_find_group_ifrs": next_action="find_group_report_keep_ras_separate"
        else: next_action="discover_group_source"
        rows.append({"issuer_key":k,"tickers":t,"source_route":route,"period_end":r["baseline_period_end"],
          "sector_template":s[k]["template_candidate"],"group_sector_verified":False,
          "cash_research":cv[0] if cv else None,"conditional_equity_research":ev[0] if ev else None,
          "ras":{"status":r["ras_model_status"],"balance_diagnostics":g[k]["ratios_pct"],"cashflow_source_status":rc[k]["status"]},
          "observed_ras_rules":[z for z in s[k]["ras_rules"] if z["status"]=="condition_observed"],
          "agent_roles":a[k]["roles"],"hypothesis_gates":checks,"next_research_action":next_action,
          "fair_value":None,"investment_signal":None,"portfolio_allocation":None})
    counts={"issuers":len(rows),"mapped_instruments":len(lookup),"cash_models":sum(x["cash_research"] is not None for x in rows),"cash_stress_models":sum(bool((x["cash_research"] or {}).get("sensitivity")) for x in rows),"conditional_equity_models":sum(x["conditional_equity_research"] is not None for x in rows),"ras_cash_candidates":sum(x["ras"]["cashflow_source_status"].startswith("raw_cashflow_candidate") for x in rows),"verified_fair_values":0,"investment_signals":0}
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),"source_sha256":h,"counts":counts,"rows":rows,
        "unresolved_instruments":d["coverage"]["unresolved_instruments"],"limitations":["Pinned snapshots, not a fresh market scan.","Conditional cash and equity models retain different scopes and periods. No cross-company scoring or ranking.","Agent roles and gates do not verify missing consolidated data. No valuation or allocation promoted."]}
    Path("market_research_packet.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    lines=["# Единый исследовательский отчёт MOEX","Данные из сохранённых запусков; не торговые рекомендации.","","## Покрытие"]
    lines += ["- "+k+": "+str(v) for k,v in counts.items()]
    lines += ["","## Денежные модели","| Тикер | Период | Остаток | Единицы | Стресс |","|---|---|---:|---|---:|"]
    for row in rows:
        c=row["cash_research"]
        if not c: continue
        stress=next((x["residual"] for x in (c.get("sensitivity") or {}).get("scenarios",[]) if x["scenario"]=="combined_stress"),"не рассчитан")
        lines.append("| "+" | ".join([c["ticker"],c["period_end"],c["current_residual"],c["unit"],stress])+" |")
    lines += ["","## Условные оценки по сценариям (не справедливая стоимость)"]
    for row in rows:
        e=row["conditional_equity_research"]
        if e: lines.append("- "+e["ticker"]+": "+", ".join(z["scenario"]+" = "+str(z["conditional_rub_per_share"]) for z in e["scenarios"])+" ₽ на выпущенную/расчётную акцию; "+e["scope_limit"])
    lines += ["","## Очередь исследования"]
    lines += ["- "+k+": "+str(v) for k,v in Counter(r["next_research_action"] for r in rows).items()]
    lines += ["","## Ограничения"]+["- "+v for v in out["limitations"]]
    Path("market_research_packet.md").write_text("\n".join(lines)+"\n")
    print("MARKET_RESEARCH_PACKET",json.dumps(counts),flush=True)
    print("MARKET_RESEARCH_NEXT",json.dumps(dict(Counter(r["next_research_action"] for r in rows))),flush=True)
if __name__=="__main__": main()
