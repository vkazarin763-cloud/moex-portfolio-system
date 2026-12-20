"""Shared sector research requirements and conditional RAS hypotheses, no trading."""
import json,os,time,string
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from datetime import datetime,timezone
import requests
from portfolio_engine.fundamentals.issuer_analyst_research import call,ProviderModeration,ProviderRateLimit,ProviderFailure

# These are model requirements, not confirmed group-sector assignments.
TEMPLATES={
 "utilities":("regulated_cash_flow",["tariffs","output","capex","net_debt","operating_cash_flow"]),
 "telecom":("subscription_cash_flow",["subscriber_revenue","oibda","capex","net_debt","operating_cash_flow"]),
 "metal_ore_mining":("commodity_cash_flow",["realized_price","production","unit_cost","capex","net_debt"]),
 "metals":("commodity_cash_flow",["realized_price","sales_volume","unit_cost","capex","net_debt"]),
 "oil_gas_extraction":("commodity_cash_flow",["realized_price","production","taxes","capex","net_debt"]),
 "refining":("commodity_cash_flow",["refining_margin","throughput","taxes","capex","net_debt"]),
 "chemicals":("commodity_cash_flow",["realized_price","sales_volume","input_cost","capex","net_debt"]),
 "financial_or_holding":("bank_or_holding_review",["group_business_mix","consolidated_scope","capital_requirements"]),
 "holding_or_management":("holding_review",["subsidiary_values","parent_debt","minority_interests","group_business_mix"]),
 "financial_services":("financial_review",["group_business_mix","capital_requirements","credit_cost"]),
 "insurance":("insurance_review",["combined_ratio","solvency","investment_income"]),
 "retail":("consumer_cash_flow",["like_for_like_sales","gross_margin","lease_liabilities","capex"]),
 "wholesale":("working_capital_cash_flow",["gross_margin","inventory","receivables","payables","debt"]),
 "technology":("growth_cash_flow",["segment_revenue","adjusted_margin","capex","share_dilution"]),
 "information_services":("growth_cash_flow",["segment_revenue","adjusted_margin","capex","share_dilution"]),
 "real_estate":("asset_cash_flow",["property_values","rental_income","vacancy","debt"]),
 "transport":("asset_cash_flow",["traffic","yield","fleet_capex","lease_liabilities","debt"]),
 "agriculture":("commodity_cash_flow",["realized_price","harvest","unit_cost","capex","net_debt"]),
}
def d(x):
    return Decimal(x) if x is not None else None
def analyze(p):
    v=p["ratios_pct"]
    if p["model_status"]!="preliminary_legal_entity_ratios_unit_consistency_unverified": return []
    checks=[]
    def add(name,keys,test,statement,check):
        xs=[d(v.get(k)) for k in keys]
        if any(x is None or not x.is_finite() for x in xs): state="insufficient_evidence"
        else: state="condition_observed" if test(*xs) else "condition_not_observed"
        checks.append({"rule":name,"inputs":keys,"status":state,"hypothesis":statement if state=="condition_observed" else None,"next_check":check})
    add("growth_profit_divergence",["revenue_growth","net_profit_margin"],lambda a,b:a>0 and b<0,
        "Рост выручки при отрицательной чистой марже требует проверки затрат и разовых статей.",
        "Сверить себестоимость, финансовые расходы и консолидированную прибыль.")
    add("operating_loss",["operating_profit_margin"],lambda a:a<0,
        "Отрицательная маржа продаж юрлица совместима с операционными трудностями, но не доказывает убыток группы.",
        "Сверить сегменты, внутригрупповые обороты и операционную прибыль МСФО.")
    add("net_loss_despite_operating_profit",["operating_profit_margin","net_profit_margin"],lambda a,b:a>0 and b<0,
        "Разрыв прибыли от продаж и чистого результата требует проверки прочих и финансовых статей.",
        "Проверить проценты, прочие доходы и расходы.")
    add("negative_equity",["equity_to_assets"],lambda a:a<0,
        "Отрицательный капитал юрлица требует отдельной проверки обязательств и поддержки группы.",
        "Сверить капитал, структуру долга и источники ликвидности.")
    return checks
def main():
    raw=Path("mass_fundamental_profiles.json").read_bytes()
    u_raw=Path("unified_fundamental_coverage.json").read_bytes()
    p,u=json.loads(raw),json.loads(u_raw)
    for x in (p,u):
        if x.get("research_only") is not True or x.get("trading_enabled") is not False: raise ValueError("Research only")
    if u["source_sha256"]["ras"]!=sha256(raw).hexdigest(): raise ValueError("Profile mismatch")
    profiles={x["issuer_key"]:x for x in p["profiles"]}
    rows=[]; packets=[]
    for row in u["rows"]:
        x=profiles[row["issuer_key"]]
        if x["tickers"]!=row["tickers"]: raise ValueError("Ticker mismatch")
        sector=x["legal_entity_sector_hint"]
        template,needs=TEMPLATES.get(sector,("general_review",["group_sector","revenue","profit","operating_cash_flow","capex","debt"]))
        checks=analyze(x)
        rows.append({"issuer_key":row["issuer_key"],"tickers":row["tickers"],"sector_hint":sector,
          "group_sector_verified":False,"template_candidate":template,"required_group_fields":needs,
          "route":row["route"],"ras_rules":checks,"fair_value":None})
        if checks and row["route"]=="ras_preliminary_find_group_ifrs":
            facts=[{"id":letter,"type":"financial","data":{"metric":k,"value":v,"unit":"percent","period_end":"2025-12-31","basis":"RAS_legal_entity_only"},"status":"conditional_same_form_unit_consistency_unverified"}
                  for letter,(k,v) in zip(string.ascii_uppercase,[(k,v) for k,v in x["ratios_pct"].items() if v is not None])]
            if len(facts)>=2:
                packets.append({"ticker":row["tickers"][0],"facts":facts,"limitations":["Только РСБУ юридического лица, не группа. Единообразие единиц внутри формы не подтверждено. Не считать коэффициенты доказанными фактами группы. Гипотезы только условные.","ОКВЭД юрлица не доказывает отрасль группы."],"sector_hint":sector,"source_reports_sha256":x["source_reports_sha256"],"source_url":x["source_url"]})
    # Deterministic market-wide rules plus a small diverse AI pilot, no Finam content sent.
    selected=[]; sectors=set()
    for packet in sorted(packets,key=lambda x:x["ticker"]):
        if packet["sector_hint"] not in sectors:
            selected.append(packet); sectors.add(packet["sector_hint"])
        if len(selected)>=3: break
    reviews=[]; failures=[]; rate_limited=set(); last=None
    for pck in selected:
        batch=[{k:pck[k] for k in ("ticker","facts","limitations")}]
        for provider in ("groq","gigachat"):
            if provider in rate_limited: continue
            try:
                if provider=="groq":
                    if last is not None: time.sleep(max(0,22-(time.monotonic()-last)))
                    last=time.monotonic()
                result,model=call(batch,provider)
                reviews.append({"ticker":pck["ticker"],"provider":provider,"model":model,"review":result[0],"evidence":pck,"status":"unverified_legal_entity_hypotheses"})
                break
            except ProviderModeration:
                failures.append({"ticker":pck["ticker"],"provider":provider,"reason":"moderation"}); break
            except ProviderRateLimit:
                rate_limited.add(provider); failures.append({"ticker":pck["ticker"],"provider":provider,"reason":"rate_limit"})
            except (ValueError,TypeError,KeyError,IndexError,AttributeError,requests.RequestException,ProviderFailure) as e:
                failures.append({"ticker":pck["ticker"],"provider":provider,"reason":type(e).__name__})
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
      "profiles_sha256":sha256(raw).hexdigest(),"unified_sha256":sha256(u_raw).hexdigest(),"rows":rows,"ai_reviews":reviews,"ai_failures":failures,
      "limitations":["Sector template candidates only; no confirmed group classification or valuation.","RAS rules conditional on units and scope; no financial inference about group or investment decision.","AI reviews are unverified hypotheses; only public derived RAS ratios sent."]}
    Path("mass_sector_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("MASS_SECTOR_MODELS",len(rows),json.dumps(dict(Counter(r["template_candidate"] for r in rows))),flush=True)
    print("MASS_RULE_COVERAGE",sum(bool(r["ras_rules"]) for r in rows),json.dumps(dict(Counter(c["status"] for r in rows for c in r["ras_rules"]))),flush=True)
    print("MASS_AI_COVERAGE",len(selected),len(reviews),json.dumps(failures),flush=True)
    for r in reviews: print("MASS_AI_REVIEW",r["ticker"],r["provider"],json.dumps(r["review"],ensure_ascii=False),flush=True)
if __name__=="__main__": main()
