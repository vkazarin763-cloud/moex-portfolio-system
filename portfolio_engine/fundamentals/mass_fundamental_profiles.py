"""Mass legal-entity financial profiles from the FNS snapshot; no fair value or signals."""
import json,math,re
from collections import Counter
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from decimal import Decimal

# Routing hypotheses from the legal entity's primary OKVED, not verified group sectors.
SECTORS={"01":"agriculture","06":"oil_gas_extraction","07":"metal_ore_mining",
"08":"other_mining","19":"refining","20":"chemicals","21":"pharma","24":"metals",
"35":"utilities","46":"wholesale","47":"retail","49":"transport","50":"transport",
"51":"transport","61":"telecom","62":"technology","63":"information_services",
"64":"financial_or_holding","65":"insurance","66":"financial_services","68":"real_estate",
"70":"holding_or_management","86":"healthcare"}

def ratio(v,a,b,*,growth=False):
    x,y=v.get(a),v.get(b)
    if type(x) not in (int,float) or type(y) not in (int,float) or not math.isfinite(x) or not math.isfinite(y) or y<=0: return None
    d=Decimal(str(x))/Decimal(str(y))-(1 if growth else 0)
    return str((d*100).quantize(Decimal("0.01")))

def profile(group,row):
    out={"issuer_key":group["issuer_key"],"tickers":group["tickers"],"source_status":row["status"],
         "group_sector_verified":False,"group_ifrs_available":False,"fair_value":None,"ratios_pct":{},
         "reporting_basis":"RAS_legal_entity","model_status":"withheld"}
    code=row.get("okved2")
    out["okved2"]=code
    out["legal_entity_sector_hint"]=SECTORS.get(str(code)[:2],"unknown")
    if row["status"]!="reports_found": return out
    reports=[p for p in row["reports"] if p.get("basis")=="RAS_legal_entity" and p.get("period")=="2025"]
    if len(reports)!=1:
        out["model_status"]="withheld_missing_or_ambiguous_2025"
        return out
    p=reports[0]
    f=p["financial_fields"]
    out.update(report_year=2025,publication_date=p.get("publication_date"),source_url=p["pdf_url"],
        source_reports_sha256=row["reports_sha256"],correction_id=p["correction_id"],
        balance_check=f["balance_check"],unit_status=f["unit_status"])
    if f["balance_check"]!="equal":
        out["model_status"]="withheld_balance_check"
        return out
    v=f["raw_values"]
    # Same-form ratios only; no cross-form scales, cash totals or RUB conversion.
    # Conditional on consistent units within each form, not independently verified.
    if out["legal_entity_sector_hint"] in {"financial_or_holding","financial_services","insurance","holding_or_management","unknown"}:
        out["model_status"]="withheld_specialized_or_unknown_legal_entity_scope"
        return out
    pairs={
      "revenue_growth":("financialResult.current2110","financialResult.previous2110",True),
      "net_profit_margin":("financialResult.current2400","financialResult.current2110",False),
      "operating_profit_margin":("financialResult.current2200","financialResult.current2110",False),
      "equity_to_assets":("balance.current1300","balance.current1600",False),
      "cash_to_assets":("balance.current1250","balance.current1600",False),
    }
    out["ratios_pct"]={k:ratio(v,a,b,growth=g) for k,(a,b,g) in pairs.items()}
    out["model_status"]="preliminary_legal_entity_ratios_unit_consistency_unverified" if any(x is not None for x in out["ratios_pct"].values()) else "withheld_missing_ratios"
    return out

def main():
    identity=Path("issuer_identity_candidates.json").read_bytes()
    raw=Path("fns_disclosure_probe.json").read_bytes()
    i,s=json.loads(identity),json.loads(raw)
    for d in (i,s):
        if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Nonresearch input")
    if s["identity_sha256"]!=sha256(identity).hexdigest(): raise ValueError("Identity hash mismatch")
    groups=i["issuer_groups"]
    rows={r["issuer_key"]:r for r in s["rows"]}
    if len(rows)!=len(s["rows"]) or set(rows)!={g["issuer_key"] for g in groups} or s.get("deferred_count")!=0: raise ValueError("Incomplete coverage")
    profiles=[]
    for g in groups:
        r=rows[g["issuer_key"]]
        if r["tickers"]!=g["tickers"]: raise ValueError("Ticker mismatch")
        profiles.append(profile(g,r))
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
      "fns_sha256":sha256(raw).hexdigest(),"identity_sha256":sha256(identity).hexdigest(),"profiles":profiles,
      "unresolved_instruments":[r["secid"] for r in i["instruments"] if r["issuer_key"] is None],
      "limitations":["FY2025 legal-entity RAS only; not current group IFRS.",
       "Ratios are conditional on same-form units; no absolute monetary values, fair values, ranking, or investment signals.",
       "OKVED is a legal-entity activity hint, not a group-sector classification. Specialized and unknown activities withheld."]}
    Path("mass_fundamental_profiles.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("MASS_PROFILE_COVERAGE",len(profiles),json.dumps(dict(Counter(p["model_status"] for p in profiles))),flush=True)
    print("MASS_SECTOR_HINTS",json.dumps(dict(Counter(p["legal_entity_sector_hint"] for p in profiles))),flush=True)
    print("MASS_RATIOS",json.dumps(dict(Counter(k for p in profiles for k,v in p["ratios_pct"].items() if v is not None))),flush=True)
if __name__=="__main__": main()
