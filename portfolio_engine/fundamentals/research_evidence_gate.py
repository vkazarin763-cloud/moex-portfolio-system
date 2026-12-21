"""Independent evidence gate and same-form balance-sheet diagnostics."""
import json,re
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from datetime import datetime,timezone

def load(path):
    raw=Path(path).read_bytes(); obj=json.loads(raw)
    if obj.get("research_only") is not True or obj.get("trading_enabled") is not False: raise ValueError("Nonresearch input")
    return obj,sha256(raw).hexdigest()

def number(v,k):
    x=v.get(k)
    if type(x) not in (int,float): return None
    d=Decimal(str(x))
    return d if d.is_finite() and d>=0 else None

def diagnostics(v):
    a=number(v,"balance.current1600"); ca=number(v,"balance.current1200")
    cl=number(v,"balance.current1500"); cash=number(v,"balance.current1250")
    lt=number(v,"balance.current1410"); st=number(v,"balance.current1510")
    def pct(x,y):
        return str((x/y*100).quantize(Decimal("0.01"))) if x is not None and y is not None and y>0 else None
    # Current liabilities are not synonymous with interest-bearing debt.
    # No inference that omitted lines equal zero; no cross-form money ratios.
    return {"current_assets_to_current_liabilities_pct":pct(ca,cl),
            "cash_to_current_liabilities_pct":pct(cash,cl),
            "reported_borrowings_to_assets_pct":pct(lt+st if lt is not None and st is not None else None,a),
            "short_term_borrowings_to_assets_pct":pct(st,a)}

def gate(item,critique):
    text=item["hypothesis"]+" "+(critique or {}).get("reason","")
    metrics={f["data"]["metric"] for f in item["facts"]}
    gaps=[]
    if re.search(r"ликвидност",text,re.I) and not metrics.intersection({"current_assets_to_current_liabilities_pct","cash_to_current_liabilities_pct"}):
        gaps.append("liquidity_not_measured_by_cash_to_assets")
    if re.search(r"долгов\w*\s+нагруз|за[её]мн|финансов\w*\s+рычаг|внешн\w*\s+финансир",text,re.I) and not metrics.intersection({"reported_borrowings_to_assets_pct","short_term_borrowings_to_assets_pct"}):
        gaps.append("borrowings_not_measured_by_equity_share")
    if re.search(r"рост\w*\s+выруч\w*\s+опережает\s+динамику\s+операционной\s+маржи",text,re.I):
        gaps.append("growth_rate_not_comparable_with_margin_level")
    if re.search(r"низк\w*\s+дол[яиюе]\s+собственного\s+капитала|умерен\w*\s+дол[яиюе]\s+собственного\s+капитала|высок\w*\s+дол[яиюе]\s+собственного\s+капитала",text,re.I):
        gaps.append("qualitative_equity_threshold_not_defined")
    return {"id":item["id"],"critic_verdict":(critique or {}).get("verdict"),"semantic_flags":gaps,
        "status":"requires_revision_or_evidence" if gaps else "conditional_only_unverified",
        "group_conclusion_allowed":False,"valuation_allowed":False}

def main():
    f,fh=load("fns_disclosure_probe.json"); p,ph=load("mass_fundamental_profiles.json")
    s,sh=load("mass_sector_research.json"); m,mh=load("multi_agent_research.json")
    if p["fns_sha256"]!=fh or s["profiles_sha256"]!=ph or m["sources"]["sector"]!=sh: raise ValueError("Snapshot mismatch")
    rows={r["issuer_key"]:r for r in f["rows"]}
    if len(rows)!=len(f["rows"]) or set(rows)!={r["issuer_key"] for r in p["profiles"]}: raise ValueError("Issuer coverage mismatch")
    results=[]
    for profile in p["profiles"]:
        key=profile["issuer_key"]; r=rows[key]
        if r["tickers"]!=profile["tickers"]: raise ValueError("Ticker mismatch")
        out={"issuer_key":key,"tickers":r["tickers"],"status":"withheld","ratios_pct":{}}
        if profile["model_status"]=="preliminary_legal_entity_ratios_unit_consistency_unverified":
            candidates=[x for x in r["reports"] if x.get("period")=="2025" and x.get("basis")=="RAS_legal_entity"]
            if len(candidates)!=1 or candidates[0]["correction_id"]!=profile["correction_id"]: raise ValueError("Report mismatch")
            report=candidates[0]; ff=report["financial_fields"]
            if ff["balance_check"]!="equal": raise ValueError("Balance mismatch")
            out.update(status="conditional_same_form_diagnostics",ratios_pct=diagnostics(ff["raw_values"]),
                basis="RAS_legal_entity",report_year=2025,source_reports_sha256=r["reports_sha256"],source_url=report["pdf_url"],
                unit_status=ff["unit_status"])
        results.append(out)
    from portfolio_engine.fundamentals.multi_agent_research import critique_input
    critiques={r["id"]:r for x in m["rows"] for r in x["roles"]["critic"]["reviews"]}
    gates=[gate(x,critiques.get(x["id"])) for x in critique_input(s["ai_reviews"])]
    result={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
        "source_sha256":{"fns":fh,"profiles":ph,"sector":sh,"multi_agent":mh},"rows":results,"hypothesis_gates":gates,
        "limitations":["Legal entity FY2025 only; same-form scale consistency remains unverified.",
        "Reported borrowings lines 1410 and 1510 are not total financial debt or consolidated net debt.",
        "Cash/current liabilities excludes short-term investments; not a full absolute liquidity ratio.",
        "Text flags are targeted screening rules, not complete semantic validation. No approval for group valuation or trading."]}
    Path("research_evidence_gate.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print("BALANCE_DIAGNOSTICS",sum(r["status"]=="conditional_same_form_diagnostics" for r in results),json.dumps(dict(Counter(k for r in results for k,v in r["ratios_pct"].items() if v is not None))),flush=True)
    print("HYPOTHESIS_GATE",len(gates),json.dumps(dict(Counter(g["status"] for g in gates))),flush=True)
    for g in gates: print("HYPOTHESIS_GATE_ROW",json.dumps(g),flush=True)
if __name__=="__main__": main()
