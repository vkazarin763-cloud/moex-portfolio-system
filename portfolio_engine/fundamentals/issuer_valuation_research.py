"""Descriptive issued-share-value ratios, not fair values or trading decisions."""
import json
from decimal import Decimal, InvalidOperation
from datetime import datetime
from pathlib import Path
from hashlib import sha256

CLASSES={"SBER":{"SBER","SBERP"}}
# Research-only policy: last known trade, bounded to four calendar days.
MAX_REFERENCE_AGE_SECONDS=96*60*60
ALLOWED={"revenue","profit_attributable_to_shareholders","normalized_attributable_profit_ex_fx",
         "profit_for_period","net_income","adjusted_net_income","IFRS group net income",
         "net_income_ifrs16","net_income_pre_ifrs16"}

def num(x):
    d=Decimal(str(x))
    if not d.is_finite(): raise ValueError("Nonfinite value")
    return d

def issued_value(profile,observed):
    t=profile["ticker"]
    rows=profile["market_refresh"]
    expected=CLASSES.get(t,{t})
    if len(rows)!=len(expected) or {r["ticker"] for r in rows}!=expected:
        return None,[],"share_class_coverage_missing"
    result=[]
    for r in rows:
        try:
            e=r["market_evidence"]; q=e["quote"]; c=e["share_class"]
            if r["status"] not in {"recent_at_collection","older_last_trade"} or e["errors"] or c["finam_isin_confirmed"] is not True:
                return None,[],"market_evidence_unavailable_or_old"
            age=(observed-datetime.fromisoformat(q["timestamp"])).total_seconds()
            if not 0<=age<=MAX_REFERENCE_AGE_SECONDS:
                return None,[],"last_trade_outside_96h_research_window"
            if q.get("kind")!="last_trade_not_close" or q.get("is_data_snapshot") is not False:
                return None,[],"not_confirmed_last_trade"
            class_age=(observed-datetime.fromisoformat(c["observed_at"])).total_seconds()
            if not 0<=class_age<=3600 or e.get("share_class_status")!="verified_at_collection":
                return None,[],"share_class_observation_unavailable_or_old"
            if c["SECID"]!=r["ticker"] or c["CURRENCYID"]!="SUR" or c["BOARDID"]!="TQBR":
                return None,[],"share_class_identity_or_currency_mismatch"
            n=num(c["ISSUESIZE"]); price=num(q["last"])
            if n<=0 or n!=n.to_integral_value() or price<=0:
                return None,[],"invalid_price_or_issued_count"
            value=n*price
            if num(r["issued_value_rub"])!=value:
                return None,[],"issued_value_mismatch"
            result.append({"ticker":r["ticker"],"last_trade_rub":str(price),"issued_shares":str(n),
                "issued_value_rub":str(value),"timestamp":q["timestamp"],"age_seconds_at_report":int(age),
                "share_class_source_url":c.get("source_url"),"share_class_observed_at":c["observed_at"],
                "price_reference_status":"recent_last_trade" if age<=300 else "dated_last_trade_not_live",
                "isin":c.get("ISIN")})
        except (KeyError,TypeError,ValueError,InvalidOperation):
            return None,[],"invalid_market_evidence"
    timestamps=[datetime.fromisoformat(r["timestamp"]) for r in result]
    if (max(timestamps)-min(timestamps)).total_seconds()>300:
        return None,[],"share_class_last_trade_times_not_comparable"
    status="dated_last_trade_issued_value_only" if any(r["age_seconds_at_report"]>300 for r in result) else "recent_last_trade_issued_value_only"
    return sum((num(r["issued_value_rub"]) for r in result),Decimal(0)),result,status

def denominator(p,m):
    t=p["ticker"]; f=p["financial_evidence"]; name=m["metric"]
    if m.get("unit")!="billion RUB":
        return None,"currency_or_unit_mismatch",None
    if name not in ALLOWED:
        return None,"metric_not_allowed",None
    # Compare stored denominator against explicit period bridge, never annualize YTD.
    integrated=f.get("integrated_dossier")
    if integrated:
        block=integrated["ttm"]
        matches=[x for x in block["metrics"] if x["metric"]==name]
        if len(matches)!=1: return None,"missing_ttm_components",None
        x=matches[0]; a=x["inputs"]
        if x["unit"]!=m["unit"] or block["period_end"]!=p["report_period_end"]:
            return None,"period_or_unit_mismatch",None
        if a["method"]=="bridge":
            d=num(a["fy"])-num(a["prior_ytd"])+num(a["current_ytd"])
        elif a["method"]=="disjoint_periods":
            d=num(a["prior_tail"])+num(a["current_ytd"])
        else: return None,"unrecognized_ttm_method",None
        if d!=num(x["ttm"]): return None,"ttm_arithmetic_mismatch",None
        sources=block["sources"]
        quality=x.get("verification","saved_source_claim")
        # No upgrade to verified merely from an arithmetic match.
        if t=="PHOR": quality="primary_text_columns_pending_visual_review"
    else:
        block=f["valuation_evidence"].get("ttm")
        if not block: return None,"missing_ttm_components",None
        if block["period_end"]!=p["report_period_end"] or block["unit"]!=m["unit"]:
            return None,"period_or_unit_mismatch",None
        matches=[x for x in block.get("metrics",[block]) if x["metric"]==name]
        if len(matches)!=1: return None,"missing_ttm_components",None
        x=matches[0]
        d=num(x["fy2025"])-num(x["prior_ytd"])+num(x["current_ytd"])
        if d!=num(x["value"]): return None,"ttm_arithmetic_mismatch",None
        sources=block["sources"]
        quality="preliminary_saved_source_claim_requires_primary_recheck"
    if d<=0 or d!=num(m["value"]): return None,"nonpositive_or_inconsistent_ttm",None
    return d,quality,{"source_urls_or_records":sources,"period_end":block["period_end"],
                      "unit":m["unit"],"metric":name,"value":str(d),"source_quality":quality,
                      "arithmetic_recomputed":True,"independent_primary_reverification":False}

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    refresh=json.loads(raw)
    if refresh.get("research_only") is not True or refresh.get("trading_enabled") is not False:
        raise ValueError("Research-only refresh required")
    observed=datetime.fromisoformat(refresh["observed_at"])
    profiles=[]
    for r in refresh["profiles"]:
        p=r["baseline_financial_and_verified_event_evidence"]
        if p["ticker"]!=r["ticker"]: raise ValueError("Issuer identity mismatch")
        value,classes,market_status=issued_value(r,observed)
        ratios=[]
        for m in p["market"].get("ttm_proxies",[]):
            item={"metric":m["metric"],"status":"withheld","ratio":None}
            try:
                d,quality,details=denominator(p,m)
                item["denominator"]=details
                if d is None: item["reason"]=quality
                elif value is None: item["reason"]=market_status
                else:
                    item.update(status="descriptive_preliminary_issued_value_ratio",
                        ratio=str((value/(d*Decimal(1000000000))).quantize(Decimal("0.001"))),
                        numerator_definition="last_trade_price_times_issued_shares_all_listed_classes",
                        source_quality=quality,price_reference_status=market_status,
                        price_timestamps=[r["timestamp"] for r in classes],
                        oldest_price_age_seconds=max(r["age_seconds_at_report"] for r in classes))
            except (KeyError,ValueError,TypeError,InvalidOperation) as e:
                item["reason"]=type(e).__name__
            ratios.append(item)
        profiles.append({"ticker":r["ticker"],"market_status":market_status,
                         "issued_value_rub":str(value) if value is not None else None,
                         "classes":classes,"ratios":ratios,"verified_market_cap_rub":None,
                         "fair_value_rub":None,"ttm_coverage":"available" if ratios else "missing"})
        print("VALUATION_PROFILE",r["ticker"],market_status,json.dumps(ratios,ensure_ascii=False))
    result={"research_only":True,"trading_enabled":False,"observed_at":refresh["observed_at"],
            "source_sha256":sha256(raw).hexdigest(),"baseline_as_of":refresh["baseline_as_of"],
            "source_collection_complete":refresh["collection_complete"],"profiles":profiles,
            "limitations":["Issued shares may include treasury shares; numerator is not verified capitalization.",
             "Last trades older than five minutes but no older than 96 hours at the dated snapshot are descriptive references only, not live/executable prices or official closes.",
             "96 hours is an explicit research availability convention, not a calibrated trading threshold.",
             "Ratios are descriptive preliminary comparisons, not P/E, P/S or fair value estimates.",
             "TTM arithmetic is recomputed from saved inputs; original disclosure validity is not re-established.",
             "Different profit scopes and accounting bases are deliberately not ranked against each other.",
             "No current FX conversion of historical USD earnings, EV/EBITDA, price target, ranking, allocations or orders."]}
    Path("issuer_valuation_research.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Preliminary descriptive valuation ratios","As of "+result["observed_at"],
           "| Issuer | Metric | Issued value / TTM | Status |","|---|---|---:|---|"]
    for p in profiles:
        if not p["ratios"]: lines.append("| "+p["ticker"]+" | No TTM | — | withheld |")
        for r in p["ratios"]:
            lines.append("| "+p["ticker"]+" | "+r["metric"]+" | "+str(r["ratio"] or "—")+" | "+r.get("reason",r["status"]+"; "+r.get("price_reference_status","")+"; age seconds: "+str(r.get("oldest_price_age_seconds","—")))+" |")
    lines+=["","## Limitations"]+["- "+s for s in result["limitations"]]
    Path("issuer_valuation_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("VALUATION_COVERAGE",len(profiles),sum(p["issued_value_rub"] is not None for p in profiles),
          sum(r["ratio"] is not None for p in profiles for r in p["ratios"]),
          sum(r["ratio"] is None for p in profiles for r in p["ratios"]))
if __name__=="__main__":
    main()
