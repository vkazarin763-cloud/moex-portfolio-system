"""Shared valuation arithmetic and dated scenario routing. Research only.

A conditional PV is not a verified fair value, a forecast, or a portfolio action.
All currency conversion and accounting bridges must be explicit upstream.
"""
import json
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from portfolio_engine.fundamentals.distribution_model import number as n, distribution_pv
from portfolio_engine.fundamentals.sector_model_engine import load, ROOT

BN=D(10)**9
AS_OF=date(2026,12,20)
LEDGERS={
 "SBER":("sber_conditional_equity_evidence","bank_clean_surplus"),
 "NVTK":("nvtk_conditional_equity_evidence","cash_residual_distribution"),
 "PLZL":("plzl_delayed_distribution_evidence","finite_gold_distribution"),
 "PHOR":("phor_conditional_equity_evidence","incremental_cash_bridge"),
 "X5":("x5_conditional_equity_evidence","lease_consistent_margin_bridge"),
 "MTSS":("mtss_conditional_equity_evidence","dividend_budget"),
}
EXPECTED={"SBER","NVTK","PLZL","PHOR","X5","MTSS","GMKN","YDEX","RUAL","RTKM"}

def fmt(x):
    return str(n(x).quantize(D(".01")))

def pct(x):
    return n(x)/100

def rates(discount,growth=None):
    r=n(discount); g=None if growth is None else n(growth)
    if not 0<r<1 or (g is not None and not -1<g<r):
        raise ValueError("Invalid discount/growth")
    return r,g

def discounted_cash(flows,discount,terminal_next=None,growth=None):
    """Signed annual flow PV. Explicit terminal next-year flow or no terminal."""
    r,g=rates(discount,growth)
    xs=[n(x) for x in flows]
    if not xs or len(xs)>100 or (terminal_next is None)!=(g is None):
        raise ValueError("Invalid cash horizon/terminal")
    explicit=sum((x/(1+r)**j for j,x in enumerate(xs,1)),D(0))
    terminal=D(0)
    if terminal_next is not None:
        nxt=n(terminal_next)
        if nxt<=0: raise ValueError("Nonpositive continuing cash flow")
        terminal=nxt/(r-g)/(1+r)**len(xs)
    return explicit,terminal

def fcff_equity(flows,wacc,*,unit,terminal_next=None,growth=None,
                debt,excess_cash,nonoperating_assets,minorities,other_senior_claims):
    """All monetary quantities must use one common currency/scale.
    Operating EV excludes separately valued assets. Lease debt and flows
    must use a consistent definition, and no claim/asset may enter twice.
    """
    if unit not in {"million RUB","billion RUB","million USD","billion USD"}:
        raise ValueError("Unspecified valuation unit")
    bridge=[n(x) for x in (debt,excess_cash,nonoperating_assets,minorities,other_senior_claims)]
    if any(x<0 for x in bridge): raise ValueError("Negative bridge component")
    d,c,a,m,o=bridge
    p,t=discounted_cash(flows,wacc,terminal_next,growth)
    return {"unit":unit,"operating_value":p+t,"equity_residual":p+t-d+c+a-m-o,
            "explicit_pv":p,"terminal_pv":t}

def bank_value(book,roe,payout,terminal_roe,growth,discount,years=3):
    """Clean-surplus model with ROE on average book. DDM and RI reconcile."""
    b0,b,roe,p,rt=n(book),n(book),n(roe),n(payout),n(terminal_roe)
    r,g=rates(discount,growth)
    if not (b>0 and 0<roe<1 and 0<p<1 and 0<rt<1 and 0<=g<r and 1<=years<=30):
        raise ValueError("Invalid bank inputs")
    dividends=[]; residuals=[]
    for _ in range(years):
        earnings=roe*b/(1-roe*(1-p)/2)
        dividend=earnings*p
        residuals.append(earnings-r*b)
        dividends.append(dividend)
        b+=earnings-dividend
    e1=rt*b*(1+g/2)
    d1=e1-b*g
    if not 0<d1<=e1: raise ValueError("Invalid terminal payout")
    explicit,terminal=discounted_cash(dividends,r,d1,g)
    ri_next=e1-r*b
    ri=b0+sum((x/(1+r)**j for j,x in enumerate(residuals,1)),D(0))+ri_next/(r-g)/(1+r)**years
    if abs(ri-explicit-terminal)>D(".00000001"): raise ValueError("DDM/RI discrepancy")
    return dividends,explicit,terminal,ri,d1/e1

def sotp_equity(parts,*,unit,unallocated_debt,unallocated_cash,unallocated_claims):
    """Parts are already converted to the same unit and attributable scope.
    Each part is net of its own financing and claims. Only unallocated
    group bridge items may be applied here; no overlapping segments.
    """
    if unit not in {"million RUB","billion RUB","million USD","billion USD"} or not parts:
        raise ValueError("Invalid SOTP scope")
    ids=[p["segment_id"] for p in parts]
    if any(not x for x in ids) or len(set(ids))!=len(ids) or any(p["unit"]!=unit for p in parts):
        raise ValueError("Duplicate or incompatible SOTP segments")
    d,c,o=map(n,(unallocated_debt,unallocated_cash,unallocated_claims))
    if min(d,c,o)<0: raise ValueError("Invalid group bridge")
    return sum((n(p["attributable_equity_value"]) for p in parts),D(0))-d+c-o

def reference_market(profile,group,instruments):
    """Dated issued-class arithmetic, not current outstanding equity value."""
    classes=profile["market"]["share_classes"]
    if {c["ticker"] for c in classes}!=set(group) or len(classes)!=len(group):
        raise ValueError("Incomplete share classes")
    total=D(0); counts=D(0)
    for c in classes:
        t=c["ticker"]; q=c["quote"]
        if c["isin"]!=instruments[t]["isin"] or q["kind"]!="last_trade_not_close" or q["is_data_snapshot"] is not False:
            raise ValueError("Quote/identity basis")
        observed=datetime.fromisoformat(q["observed_at"]); stamp=datetime.fromisoformat(q["timestamp"])
        age=(observed-stamp).total_seconds()
        if observed.tzinfo is None or stamp.tzinfo is None or not 0<=age<=300 or observed.date()!=date(2026,12,19):
            raise ValueError("Dated quote scope")
        shares=n(c["issued_shares"]); price=n(q["last"])
        if shares<=0 or shares!=shares.to_integral_value() or price<=0:
            raise ValueError("Invalid share/price")
        v=shares*price
        if v!=n(c["issued_class_value_rub"]): raise ValueError("Issued value arithmetic")
        total+=v; counts+=shares
    return total,counts

def required_cash(equity,discount,growth):
    r,g=rates(discount,growth)
    v=n(equity)
    if v<=0 or g is None: raise ValueError("Invalid reverse valuation")
    return v*(r-g)

def distribution_row(s,flows,discount,growth,shares,*,unit="billion RUB",residual=None):
    r,g=rates(discount,growth)
    row={"scenario":s["id"],"assumptions":s,"discount_pct":fmt(r*100),
         "terminal_growth_pct":None if g is None else fmt(g*100),"unit":unit,
         "annual_assumed_distributions":[str(n(x)) for x in flows],
         "cash_residual_before_assumed_payout":None if residual is None else str(n(residual)),
         "conditional_rub_per_share":None,"status":"withheld_financing_unmodeled"}
    if not flows or any(n(x)<0 for x in flows) or not any(n(x)>0 for x in flows):
        return row
    if unit!="billion RUB" or n(shares)<=0: raise ValueError("Distribution scope")
    p,t=distribution_pv(flows,r,g)
    v=p+t
    row.update(status="conditional_distribution_pv",pv_explicit_bn_rub=fmt(p),
               pv_terminal_bn_rub=fmt(t),terminal_share_pct=fmt(100*t/v),
               conditional_rub_per_share=fmt(v*BN/n(shares)))
    return row

def scenarios(t,e,profile,shares,rate):
    """Normalize saved dated scenario assumptions into common cash streams.
    No AI-generated new assumptions or automatic annualization of partial periods.
    """
    sset=e.get("scenarios") or e["assumptions"]["scenarios"]
    if len(sset)!=3 or len({s["id"] for s in sset})!=3: raise ValueError("Scenario identities")
    if t=="SBER":
        a=e["actual"]; st=e["strategy"]
        if a["period_end"]!=profile["report_period_end"] or e["rate"]["maturity_years"]!=10:
            raise ValueError("Bank evidence scope")
        center=[s for s in sset if s["id"]=="strategy_reference"][0]
        if center["annual_model_roe_pct"]!=st["annual_roe_target_min_pct"] or center["annual_payout_pct"]!=st["payout_target_pct"]:
            raise ValueError("Bank strategy bridge")
        out=[]
        for s in sset:
            r=pct(rate+n(s["risk_premium_pp"])); g=pct(s["terminal_book_growth_pct"])
            div,pv,terminal,ri,tp=bank_value(a["book_value_per_share_rub"],pct(s["annual_model_roe_pct"]),
                pct(s["annual_payout_pct"]),pct(s["terminal_model_roe_pct"]),g,r)
            out.append({"scenario":s["id"],"assumptions":s,"unit":"RUB per normalized share",
                "discount_pct":fmt(r*100),"terminal_growth_pct":fmt(g*100),"annual_assumed_distributions":[str(x) for x in div],
                "conditional_rub_per_share":fmt(pv+terminal),"residual_income_crosscheck_rub":fmt(ri),
                "terminal_payout_pct":fmt(tp*100),"terminal_share_pct":fmt(100*terminal/(pv+terminal)),
                "status":"conditional_bank_ddm_ri_capital_unmodeled"})
        return out
    out=[]
    for s in sset:
        r=pct(rate+n(s.get("risk_premium_pp",s.get("premium_pp"))))
        g=pct(s["terminal_growth_pct"]) if "terminal_growth_pct" in s else None
        if t=="NVTK":
            a,i,c=e["annual"],e["interim"],e["capital"]
            if a["unit"]!=i["unit"] or a["unit"]!="million RUB" or (a["period_end"],i["period_end"],i["prior_period_end"])!=("2025-12-31","2026-06-30","2025-06-30") or n(c["issued_ordinary"])!=shares or c["isin"]!=profile["market"]["share_classes"][0]["isin"]:
                raise ValueError("TTM scope")
            ocf=(n(a["ocf"])-n(i["prior_ocf"])+n(i["ocf"]))/1000
            capex=(n(a["capex"])-n(i["prior_capex"])+n(i["capex"]))/1000
            residual=ocf*(1+pct(s["ocf_change_pct"]))-capex*(1+pct(s["capex_change_pct"]))
            f=pct(s["distributable_fraction_pct"]); growth=pct(s["annual_cash_growth_pct"])
            if not 0<f<=1 or growth<=-1: raise ValueError("Invalid cash assumptions")
            flows=[residual*f*(1+growth)**j for j in range(3)]
        elif t=="PLZL":
            a=e["assumptions"]; guide=e["guidance_2026"]
            start,first,last=(a[k] for k in ("normalized_start_year","first_hypothetical_distribution_year","last_hypothetical_distribution_year"))
            if (start,first,last)!=(2027,2030,2043) or n(a["terminal_value_rub"])!=0 or n(a["nominal_annual_growth_pct"])!=0 or e["dividend"]["resumption_guaranteed"] is not False:
                raise ValueError("Mine scenario horizon")
            sales,price,tcc,fx,capex,f=(n(s[k]) for k in ("sales_million_oz","gold_usd_oz","tcc_usd_oz","usd_rub","capex_million_usd","hypothetical_distribution_fraction_pct"))
            matched=[x for x in guide["conditional_tcc"] if n(x["gold_usd_oz"])==price and n(x["usd_rub"])==fx]
            if len(matched)!=1 or not n(matched[0]["range"][0])<=tcc<=n(matched[0]["range"][1]) or not n(guide["capex_million_usd"][0])<=capex<=n(guide["capex_million_usd"][1]) or not (sales>0 and price>tcc>0 and fx>0 and 0<f<=100):
                raise ValueError("Gold scenario inputs")
            residual=(sales*(price-tcc)-capex)*fx/1000
            flows=[D(0)]*(first-start)+[residual*f/100]*(last-first+1)
        elif t=="PHOR":
            a=e["annual"]; f=pct(e["assumptions"]["hypothetical_after_tax_cash_pass_through_pct"])
            if a["unit"]!="million RUB" or a["period_end"]!="2025-12-31" or n(a["fertilizer_product_revenue"])+n(a["other_revenue"])!=n(a["revenue"]) or n(a["sulfur_and_sulfuric_acid"])+n(a["other_raw_materials"])!=n(a["raw_materials"]) or not 0<f<=1:
                raise ValueError("Chemical cash bridge")
            delta=n(a["fertilizer_product_revenue"])*pct(s["fertilizer_revenue_change_pct"])-n(a["sulfur_and_sulfuric_acid"])*pct(s["sulfur_cost_change_pct"])-n(a["other_raw_materials"])*pct(s["other_raw_cost_change_pct"])
            residual=(n(a["issuer_fcf"])+f*delta-n(s["additional_cash_capex_million_rub"])-n(s["other_incremental_cash_drain_million_rub"]))/1000
            flows=[residual]*3
        elif t=="X5":
            a=e["actual"]; guide=e["guidance"]
            ttm=profile["financial_evidence"]["valuation_evidence"]["ttm"]
            ref=[m for m in ttm["metrics"] if m["metric"]=="revenue"]
            if a["unit"]!="million RUB" or ttm["unit"]!="billion RUB" or a["period_end"]!=ttm["period_end"] or len(ref)!=1 or n(a["pre_ifrs16_ocf_before_wc"])+n(a["pre_ifrs16_wc_change"])-n(a["pre_ifrs16_net_interest_and_tax_cash_outflow"])!=n(a["pre_ifrs16_adjusted_ocf"]):
                raise ValueError("Retail cash scope")
            fy=n(ref[0]["value"])*1000-n(a["revenue"])+n(a["prior_revenue"])
            if fy!=n(ref[0]["fy2025"])*1000 or fy<=0: raise ValueError("Retail FY bridge")
            rev=fy*(1+pct(guide["revenue_growth_pct_approx"]))*(1+pct(s["growth_vs_guidance_implied_2026_pct"]))
            residual=rev*pct(n(s["ocf_before_wc_margin_pct"])+n(s["wc_contribution_pct"])-n(s["net_interest_tax_cash_outflow_pct"])-n(s["capex_pct"]))/1000
            flows=[residual]*3
        elif t=="MTSS":
            p=e["policy"]; b=e["buyback"]; f=n(p["dividend_fraction"])
            if p["years"]!=[2027,2028] or not 0<f<1 or f+n(p["buyback_fraction"])!=1 or n(b["market_ceiling_bn"])+n(b["direct_ceiling_bn"])!=n(b["ceiling_bn"]):
                raise ValueError("Dividend policy bridge")
            flows=[n(s["total_return_2027_bn"])*f,n(s["total_return_2028_bn"])*f]
            residual=None
        else: raise ValueError("Unknown adapter")
        out.append(distribution_row(s,flows,r,g,shares,residual=residual))
    return out

def self_check():
    p,t=discounted_cash([-10,121],D(".1"))
    assert abs(p- D("90.90909090909090909090909091"))<D("1e-20") and t==0
    v=fcff_equity([100],".1",unit="million RUB",terminal_next=100,growth=0,debt=200,excess_cash=20,nonoperating_assets=10,minorities=5,other_senior_claims=0)
    assert abs(v["equity_residual"]-825)<D("1e-20")
    bank_value(100,".2",".5",".18",".04",".2")
    assert required_cash(100,".2",".05")==15
    assert sotp_equity([{"segment_id":"a","unit":"million RUB","attributable_equity_value":100} ],unit="million RUB",unallocated_debt=20,unallocated_cash=5,unallocated_claims=10)==75
    try: discounted_cash([1],".1",1,".1")
    except ValueError: pass
    else: raise AssertionError("Invalid terminal accepted")

def main():
    self_check()
    if AS_OF>datetime.now(timezone.utc).date(): raise ValueError("Future evidence")
    baseline,bh=load(ROOT/"data/research_baseline_2026_12_19.json")
    checkpoint,ch=load(ROOT/"data/public_research_checkpoint_2026_12_20.json")
    sector,sh=load("sector_model_engine.json")
    rates_ledger,rh=load(ROOT/"fundamentals/ydex_valuation_reference_2026_12_20.json")
    rate=rates_ledger["rates"]
    if rate["unit"]!="percent per annum" or not 0<=(AS_OF-date.fromisoformat(rate["effective_date"])).days<=7:
        raise ValueError("Dated benchmark scope")
    benchmark=n(rate["zero_coupon_yields"]["10"])
    profiles={p["ticker"]:p for p in baseline["profiles"]}
    groups={r["issuer_key"]:r["tickers"] for r in checkpoint["identity"]["issuer_groups"]}
    instruments={r["secid"]:r for r in checkpoint["identity"]["instruments"]}
    if groups!={r["issuer_key"]:r["tickers"] for r in sector["rows"]} or sector["source_sha256"]["baseline"]!=bh or sector["source_sha256"]["checkpoint"]!=ch:
        raise ValueError("Sector lineage")
    if {r["ticker"] for r in sector["rows"] if r.get("sector")}!=EXPECTED:
        raise ValueError("Pilot scope")
    rows=[]
    for s in sector["rows"]:
        ticker=s.get("ticker"); row={"issuer_key":s["issuer_key"],"tickers":s["tickers"],"ticker":ticker,
            "period_end":s["period_end"],"sector":s.get("sector"),"sector_method":s.get("valuation_method"),
            "missing_for_fundamental_valuation":s.get("valuation_requirements",["group_sector","primary_group_financials"]),
            "fair_value":None,"investment_signal":None,"portfolio_allocation":None,
            "forward_status":"withheld_missing_inputs","scenarios":[],"reverse_status":"withheld_missing_dated_market_reference","reverse_requirements":[]}
        if ticker in profiles:
            p=profiles[ticker]; val,shares=reference_market(p,s["tickers"],instruments)
            row.update(issued_class_value_bn_rub=fmt(val/BN),issued_count=str(shares),
                       market_reference_date="2026-12-19",market_reference_basis="dated_issued_class_arithmetic_not_verified_outstanding_equity",
                       reverse_status="conditional_steady_state_requirement")
            for premium in (7,5,3):
                for growth in (4,6,8):
                    r=pct(benchmark+premium); g=pct(growth)
                    row["reverse_requirements"].append({"discount_pct":fmt(r*100),"growth_pct":growth,
                        "required_next_year_equity_distribution_bn_rub":fmt(required_cash(val/BN,r,g))})
            if ticker in LEDGERS:
                name,method=LEDGERS[ticker]
                path=ROOT/"fundamentals"/(name+"_2026_12_20.json")
                e,h=load(path)
                actual=e.get("actual") or e.get("interim") or e.get("release")
                if e["ticker"]!=ticker or date.fromisoformat(e["review_date"])>AS_OF or actual["period_end"]!=p["report_period_end"]:
                    raise ValueError("Scenario evidence lineage")
                if "rate" in e:
                    rr=e["rate"]
                    if rr["effective_date"]!=rate["effective_date"] or n(rr.get("yield_10y_pct",rr.get("yield_pct")))!=benchmark:
                        raise ValueError("Benchmark mismatch")
                row.update(forward_status="conditional_assumptions_not_fundamental_fair_value",forward_method=method,
                           evidence_ledger=str(path),evidence_sha256=h,limitations=e["limitations"],
                           scenarios=scenarios(ticker,e,p,shares,benchmark))
        rows.append(row)
    counts={"issuers":len(rows),"sector_pilots":sum(bool(r["sector"]) for r in rows),
            "conditional_forward_issuers":sum(bool(r["scenarios"]) for r in rows),
            "conditional_reverse_issuers":sum(bool(r["reverse_requirements"]) for r in rows),
            "withheld_forward_scenarios":sum(v["conditional_rub_per_share"] is None for r in rows for v in r["scenarios"]),
            "verified_fair_values":0}
    out={"research_only":True,"trading_enabled":False,"as_of":AS_OF.isoformat(),"created_at":datetime.now(timezone.utc).isoformat(),
         "source_sha256":{"baseline":bh,"checkpoint":ch,"sector":sh,"rate":rh},"benchmark":rate,"counts":counts,"rows":rows,
         "limitations":["Dated offline evidence; no current quotes or new financial reports.",
            "All forward cash streams are explicit saved hypotheses, not normalized FCFF/FCFE forecasts. No risk calibration or probabilities.",
            "No comparison of scenario PV to quotes, no issuer ranking, signals or allocation. Reverse steady-state requirements are not forecasts.",
            "FCFF and SOTP math available but no verified group inputs to instantiate them. Bank DDM/RI excludes regulatory capital constraints.",
            "RUAL and RTKM lack a matched dated issued-capital/quote reference in this baseline. GMKN and YDEX lack supported forward cash assumptions."]}
    Path("valuation_engine.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Dated valuation research","As of "+str(AS_OF),"| Issuer | Method | Conditional scenario PV (RUB/share) | Reverse diagnostic |","|---|---|---|---|"]
    for row in rows:
        if row["sector"]:
            vals=", ".join(x["scenario"]+": "+str(x["conditional_rub_per_share"]) for x in row["scenarios"]) or "withheld"
            lines.append("| "+row["ticker"]+" | "+str(row.get("forward_method",row["sector_method"]))+" | "+vals+" | "+row["reverse_status"]+" |")
            print("VALUATION_PILOT",row["ticker"],json.dumps({"forward":row["forward_status"],"scenario_values":[{"id":x["scenario"],"rub":x["conditional_rub_per_share"]} for x in row["scenarios"]],"reverse":row["reverse_status"],"reverse_reference":next((x for x in row["reverse_requirements"] if x["discount_pct"]==fmt(benchmark+5) and x["growth_pct"]==6),None)},ensure_ascii=False),flush=True)
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("valuation_engine.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("VALUATION_ENGINE",json.dumps(counts),flush=True)
    if counts!={"issuers":217,"sector_pilots":10,"conditional_forward_issuers":6,"conditional_reverse_issuers":8,"withheld_forward_scenarios":2,"verified_fair_values":0}:
        raise SystemExit("Unexpected research coverage")
if __name__=="__main__": main()


def linked_scenarios(card):
    """Rebuild only a matched, dated issuer model. Reject changes to its assumptions."""
    t=card.get("ticker")
    if t not in LEDGERS:
        return []
    name,_=LEDGERS[t]
    ledger,_=load(ROOT/"fundamentals"/(name+"_2026_12_20.json"))
    base,_=load(ROOT/"data/research_baseline_2026_12_19.json")
    cp,_=load(ROOT/"data/public_research_checkpoint_2026_12_20.json")
    rates_data,_=load(ROOT/"fundamentals/ydex_valuation_reference_2026_12_20.json")
    rate=rates_data["rates"]
    benchmark=n(rate["zero_coupon_yields"]["10"])
    p=next(x for x in base["profiles"] if x["ticker"]==t)
    actual=ledger.get("actual") or ledger.get("interim") or ledger["release"]
    if (ledger["ticker"]!=t or date.fromisoformat(ledger["review_date"])>AS_OF
        or actual["period_end"]!=p["report_period_end"] or actual["period_end"]!=card["financial_period_end"]
        or rate["unit"]!="percent per annum" or not 0<=(AS_OF-date.fromisoformat(rate["effective_date"])).days<=7):
        raise ValueError("Source mismatch: "+t)
    if "rate" in ledger:
        rr=ledger["rate"]
        if rr["effective_date"]!=rate["effective_date"] or n(rr.get("yield_10y_pct",rr.get("yield_pct")))!=benchmark:
            raise ValueError("Benchmark mismatch")
    _,shares=reference_market(p,card["tickers"],{x["secid"]:x for x in cp["identity"]["instruments"]})
    values=scenarios(t,ledger,p,shares,benchmark)
    if values!=card["valuation"]["scenarios"]:
        raise ValueError("Updated model requires a new horizon and sensitivity snapshot: "+t)
    return values


def retail_cash_sensitivity(economics):
    """Illustrative one-year run rate and a no-growth continuation, not a price target."""
    rates_data,_=load(ROOT/"fundamentals/ydex_valuation_reference_2026_12_20.json")
    ledger,_=load(ROOT/"fundamentals/x5_conditional_equity_evidence_2026_12_20.json")
    curve=rates_data["rates"]
    if (curve["effective_date"]!="2026-12-18" or curve["unit"]!="percent per annum"
            or economics["inputs"]["capital_date"]!="2026-06-30" or economics["unit"]!="million RUB"):
        raise ValueError("Incompatible X5 evidence")
    cases=[]
    for row,s in zip(economics["cases"],ledger["scenarios"],strict=True):
        flow=n(row["projected"]["after_financing"])
        normalized=flow-n(row["assumptions"]["wc"])
        premium=n(s["premium_pp"])
        discount=pct(n(curve["zero_coupon_yields"]["10"])+premium)
        if row["name"]!=s["id"] or normalized<=0:
            raise ValueError("X5 continuation unsupported")
        first,terminal=discounted_cash([flow],discount,normalized,0)
        value=first+terminal
        cases.append(dict(case=row["name"],premium_pp=float(premium),discount_pct=float(100*discount),
                          normalized_cash=float(normalized),pv_first=float(first),pv_continuation=float(terminal),
                          conditional_equity_million_rub=round(float(value),3),
                          per_june_share_rub=round(float(value*10**6/economics["outstanding_at_period_end"]),2)))
    return dict(cases=cases,curve=curve,approved=False,valuation_date=None,
                assumptions="Illustrative full year based on June IFRS16 ratios. Nominal flat continuation, zero incremental WC after year one, full debt rollover, reinvestment and lease principal at first-year level.",
                limitations="Uncalibrated risk spreads from research ledger. No current share count, minority adjustment, new acquisitions or verified distributable cash. Different curve and base dates. Not current fair value.")
