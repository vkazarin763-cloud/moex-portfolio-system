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


def projection_inputs(ticker):
    from .valuation_engine import LEDGERS
    if ticker not in LEDGERS and ticker != "RTKM":
        return {}
    root = Path(__file__).parent
    files = [root.parent/"data/research_baseline_2026_12_19.json"]
    if ticker in LEDGERS:
        files.append(root/(LEDGERS[ticker][0]+"_2026_12_20.json"))
    if ticker == "SBER":
        files.append(root/"sber_interest_income_evidence_2026_12_20.json")
    if ticker == "X5":
        files.extend(root/(name+".json") for name in (
            "x5_consolidated_cashflow_2026_06_30","x5_cashflow_forward_scenarios",
            "x5_debt_research_2026_06_30","x5_share_basis_reconciliation_2026_12_20"))
    return {f.name:sha256(f.read_bytes()).hexdigest() for f in files}


def annual_bridge(card, documents, forecast, inputs):
    """Fixed 12-month experiments. Never feed projected metrics into valuation approval."""
    from decimal import Decimal as D
    from .operating_factor_diagnostics import financing
    if not inputs:
        return None
    t = card["ticker"]
    root = Path(__file__).parent
    out = dict(research_only=True, eligible=False, sources=inputs, cases=[], outstanding=None,
               horizon_months=12, as_of="2026-12-20")
    if t == "RTKM":
        out.update(unit=forecast["unit"], end=forecast["forecast_period_end"],
                   blocker="maturity schedule and class rights; debt reconciled separately in economics", cases=forecast["scenarios"],
                   sources={"workbook":forecast["source_sha256"]}, basis=forecast["basis_period_end"])
        return out
    baseline, *files = inputs
    profile = next((p for p in json.loads((root.parent/"data"/baseline).read_bytes())["profiles"]
                    if p["ticker"] == t), None)
    data, *extra = [json.loads((root/f).read_bytes()) for f in files]
    if any(d["ticker"] != t for d in [data,*extra]):
        raise ValueError("issuer mix")
    classes = {c["isin"]:int(c["issued_shares"]) for c in profile["market"]["share_classes"]}
    if len(classes)!=len(profile["market"]["share_classes"]) or min(classes.values())<=0:
        raise ValueError("ambiguous issued classes")
    out["issued_by_isin"] = classes
    dossier = profile["financial_evidence"].get("integrated_dossier")
    base = {}
    if dossier:
        out["issuer_ordinary"] = dossier["capital"]["issuer_issued_ordinary"]
        out["ordinary_minus_exchange"] = str(D(str(out["issuer_ordinary"]))-sum(classes.values())) if len(classes)==1 else None
        series = dossier["ttm"]
        if series["period_end"] != card["financial_period_end"]:
            raise ValueError("period mismatch")
        for r in series["metrics"]:
            v = r["inputs"]
            if v["method"] not in ("bridge","disjoint_periods") or v["metric"]!=r["metric"]:
                raise ValueError("unsupported TTM method")
            tail = D(str(v["fy"]))-D(str(v["prior_ytd"])) if v["method"]=="bridge" else D(str(v["prior_tail"]))
            total = tail + D(str(v["current_ytd"]))
            if total != D(str(r["ttm"])) or r["unit"] != ("million USD" if t=="PLZL" else "billion RUB"):
                raise ValueError("TTM mismatch "+t)
            base[r["metric"]] = float(total)
    out.update(ttm=base, basis=card["financial_period_end"], end="2027-09-30",
               unit="million RUB", blocker="unverified group and capital basis")
    def add(assumptions, **outputs):
        out["cases"].append(dict(assumptions=assumptions, projected={k:round(x,6) for k,x in outputs.items()}))

    if t == "SBER":
        from .sber_interest_income_research import interest_scenarios
        actual, guide = extra[0]["actual"], extra[0]["guidance"]
        if (actual["basis"]!="group IFRS" or actual["unit"]!="billion RUB"
                or actual["period_end"]!=card["financial_period_end"]
                or actual["capital_adequacy_N20_0_pct"]!=data["actual"]["N20_0_pct"]
                or actual["source_url"]!=data["actual"]["source_url"]
                or guide["period_start"]!="2027-01-01" or guide["period_end"]!="2027-12-31"):
            raise ValueError("SBER NII basis")
        out["calendar_2027"]=dict(interest_scenarios(actual,guide), unit="billion RUB",
            reference="9M run rate, implied earning assets, separate from ROE cases",
            observed_capital_pct=actual["capital_adequacy_N20_0_pct"],target_pct=guide["group_N20_0_target_pct"])
        book = data["actual"]["book_value_per_share_rub"]
        out.update(unit="RUB per share", opening_book=book, blocker="risk costs, regulatory capital and class rights")
        for s in data["scenarios"]:
            earnings = book*s["annual_model_roe_pct"]/100
            dividend = earnings*s["annual_payout_pct"]/100
            add(s, earnings_proxy=earnings, payout_proxy=dividend, closing_book=book+earnings-dividend)
    elif t == "MTSS":
        out.update(unit="billion RUB", blocker="bank flows and disposal profit not separated")
        for i in (-1,0,1):
            revenue = base["revenue"]*(1+i*.05)
            op = revenue*(base["oibda"]/base["revenue"]+i*.01)
            add(dict(revenue_change_pct=i*5, margin_pp=i, net_debt_constant=data["actual"]["net_debt"]),
                revenue=revenue, oibda=op, net_debt_to_oibda=data["actual"]["net_debt"]/op)
    elif t == "PLZL":
        out.update(unit="million USD", end="2027-12-31", basis="2027 normalized sales assumption",
                   blocker="TCC excludes taxes, overhead, working capital and financing")
        for s in data["assumptions"]["scenarios"]:
            volume = s["sales_million_oz"]
            spread = volume*(s["gold_usd_oz"]-s["tcc_usd_oz"])
            add(s, sales=volume*s["gold_usd_oz"], gross_mine_spread=spread,
                spread_after_capex=spread-s["capex_million_usd"], gross_delta_per_100_usd_oz=volume*100)
    elif t == "X5":
        cash, shocks, debt, capital = extra
        issued = classes[capital["isin"]]
        counts = {r["implied_count"] for r in capital["dividends"]["rows"]
                  if r["per_share_rub"]*r["implied_count"]==r["total_rub"]}
        if (issued != capital["issued"]["count"] or counts != {issued-capital["difference"]}
                or len(capital["dividends"]["rows"])!=2 or len({r["record_date"] for r in capital["dividends"]["rows"]})!=2
                or any(r["implied_count"]*r["per_share_rub"]!=r["total_rub"] for r in capital["dividends"]["rows"])):
            raise ValueError("X5 capital bridge")
        if (cash["basis"]!="consolidated IFRS including IFRS16" or
                cash["fields"]!=["operating_cash_flow","ppe_and_initial_direct_rou_costs","intangible_purchases","lease_principal"]
                or shocks["base_period_end"]!="2026-06-30" or shocks["unit"]!="million RUB"):
            raise ValueError("X5 basis")
        rows = cash["rows"]
        amounts = [a-b+c for a,b,c in zip(rows["FY2025"],rows["H12025"],rows["H12026"],strict=True)]
        d = debt["current"]
        if (amounts != cash["ttm"] or d["short"]+d["long"]!=d["total"]
                or cash["unit"]!=debt["unit"] or cash["unit"]!=out["unit"]):
            raise ValueError("X5 bridge")
        cfo,ppe,ia,lease = amounts
        out.update(basis="2026-06-30", end="2027-06-30", dividend_count=counts.pop(),
                   gap=capital["difference"], net_borrowings_ex_lease=d["total"]-d["cash"],
                   ttm=dict(zip(cash["fields"],amounts,strict=True)), blocker="current treasury holdings and financing; see dated June count in economics")
        for s in shocks["rows"]:
            factor = 1+s["outflow_change_pct"]/100
            flow = cfo*(1+s["ocf_change_pct"]/100)
            residual = flow-(ppe+ia+lease)*factor
            if abs(residual-s["residual_million_rub"])>.001:
                raise ValueError("X5 cash mismatch")
            add({k:s[k] for k in ("id","ocf_change_pct","outflow_change_pct")}, cfo=flow,
                purchases=(ppe+ia)*factor, lease=lease*factor, residual=residual)
            out["cases"][-1]["full_year_short_debt_repricing"] = financing(d["short"],round(residual,5))
    else:
        matches = [d for d in documents if d.get("archive_status")=="reproduced"
                   and d["year"]==2025 and d["months"]==12 and "cfo" in d["normalized"]]
        if len(matches)!=1 or matches[0]["normalized"]["cfo"]["currency"]!="RUB":
            out["blocker"]="FY25 cash source not unique or not reproduced"
            return out
        out["annual_pdf"] = matches[0]["pdf"]
        fy = {k:int(v["amount"])/1e6 for k,v in matches[0]["normalized"].items()}
        a,i = data["annual"],data["interim"]
        if (a["unit"]!="million RUB" or a["period_end"]!="2025-12-31" or
                i["period_end"]!=("2026-06-30" if t=="NVTK" else "2026-09-30")):
            raise ValueError("cash flow basis")
        if t=="NVTK":
            if i["unit"]!=a["unit"] or i["prior_period_end"]!="2025-06-30":
                raise ValueError("NVTK interim basis")
            out["end"]="2027-06-30"
            if (fy["cfo"]!=a["ocf"] or a["ocf"]+i["ocf"]-i["prior_ocf"]!=round(base["operating_cash_flow"]*1000)
                    or a["capex"]+i["capex"]-i["prior_capex"]!=round(base["cash_capex"]*1000)):
                raise ValueError("NVTK bridge")
            out["unit"]="billion RUB"
            # Independent price experiment, holding mix, volume and conversion ratios fixed.
            out["realized_price_sensitivity"] = []
            for price_pct in (-5,0,5):
                factor = 1+price_pct/100
                out["realized_price_sensitivity"].append(dict(
                    assumptions=dict(blended_price_rub_change_pct=price_pct, constant_volume_mix_and_margins=True),
                    projected=dict(revenue=round(base["revenue"]*factor,6),
                                   normalized_attributable_profit_ex_fx=round(base["normalized_attributable_profit_ex_fx"]*factor,6),
                                   ocf=round(base["operating_cash_flow"]*factor,6))))
            for s in data["scenarios"]:
                cfo = base["operating_cash_flow"]*(1+s["ocf_change_pct"]/100)
                capex = base["cash_capex"]*(1+s["capex_change_pct"]/100)
                add(s,cfo=cfo,capex=capex,residual=cfo-capex,
                    net_debt_before_distributions_other_flows=i["net_debt"]/1000-cfo+capex)
        else:
            if not {"revenue","cash_capex","fcf_proxy"}<=fy.keys() or fy["revenue"]!=a["revenue"]:
                out["blocker"]="unmatched annual revenue or capex"
                return out
            flow = fy["cfo"]+i["ocf_million_rub"]-i["prior_ocf_million_rub"]
            capex = fy["cash_capex"]+i["capex_million_rub"]-i["prior_capex_million_rub"]
            f = data["assumptions"]["hypothetical_after_tax_cash_pass_through_pct"]/100
            out.update(ttm_cash_million_rub=dict(cfo=flow,capex=capex),ttm_unit="billion RUB",
                       annual_proxy_minus_issuer_fcf=fy["fcf_proxy"]-a["issuer_fcf"],
                       blocker="issuer FCF definition and segment scope; interim cash columns checked separately in economics")
            for s in data["assumptions"]["scenarios"]:
                delta = (a["fertilizer_product_revenue"]*s["fertilizer_revenue_change_pct"]
                         -a["sulfur_and_sulfuric_acid"]*s["sulfur_cost_change_pct"]
                         -a["other_raw_materials"]*s["other_raw_cost_change_pct"])/100
                ocf = flow+delta*f-s["other_incremental_cash_drain_million_rub"]
                cost = capex+s["additional_cash_capex_million_rub"]
                add(dict(s,pass_through=f, exposure_year=2025), cfo=ocf, capex=cost, residual=ocf-cost,
                    operating_delta=delta)
    return out


def economic_bridge(t, p, facts):
    """Dated, unapproved research overlays. Never substitute for audited statements."""
    def require(ok):
        if not ok:
            raise ValueError("Inconsistent primary evidence: "+t)

    def series(field):
        fy, prior, current = facts[field]
        return fy-prior+current

    def cell(sheet, n):
        return next(v for k,v in facts[sheet].items() if k.endswith("!"+str(n)))

    result = dict(eligible=False, verified_perimeter=False, inputs=facts, cases=[],
                  unit=facts.get("unit"), end=p["end"], fair_value=None)
    def add(name, assumptions, **values):
        result["cases"].append(dict(name=name, assumptions=assumptions,
                                    projected={k:round(v,5) for k,v in values.items()}))

    if not p["cases"]:
        result["blocked"]=p["blocker"]
        return result
    names = ("stress","reference","recovery")
    if t in ("PHOR","X5"):
        require(facts["unit"]=="million RUB" and facts["periods"]==
                (["FY25","9M25","9M26"] if t=="PHOR" else ["FY25","H125","H126"]))
        for i in range(3):
            wc = (sum(facts[k][i] for k in ("receivables","inventory","payables"))
                  if t=="PHOR" else facts["wc"][i])
            received = facts["received"][i] if t=="X5" else 0
            require(facts["pre_wc"][i]+wc-facts["interest"][i]+received-facts["tax"][i]==facts["cfo"][i])
        result["historical_ttm"] = {k:series(k) for k,v in facts.items()
                                    if isinstance(v,list) and len(v)==3 and k!="periods"}
    if t=="PHOR":
        require(facts["annual_fileid"]==1925210 and facts["tax_rate"]==.25)
        require(series("cfo")==p["ttm_cash_million_rub"]["cfo"] and
                series("purchases")==p["ttm_cash_million_rub"]["capex"] and
                series("revenue")==round(p["ttm"]["revenue"]*1000))
        wc = sum(series(k) for k in ("receivables","inventory","payables"))
        annual_wc = sum(facts[k][0] for k in ("receivables","inventory","payables"))
        result.update(weighted_average_shares_9m=129500000, share_basis="Note 17 EPS, not current outstanding",
                      historical_wc=wc, historical_after_financing=series("cfo")-series("purchases")
                      -series("capitalized_interest")-series("lease"),
                      opening_net_debt_ex_lease=facts["debt_short"]+facts["debt_long"]-facts["cash"],
                      limits="No FX gains, financing income or acquisitions modeled. Paid interest proxies expense. No segment disclosure.")
        for name, old, contribution, shock in zip(names,p["cases"],(wc,annual_wc,0),(2,0,-2),strict=True):
            delta=old["projected"]["operating_delta"]
            interest=series("interest")+facts["debt_short"]*shock/100
            ebit=series("ebit")+delta
            pretax=ebit-interest
            tax=max(0,pretax)*facts["tax_rate"]
            before=series("pre_wc")+delta-old["assumptions"]["other_incremental_cash_drain_million_rub"]
            cfo=before+contribution-tax-interest
            capex=old["projected"]["capex"]
            fixed=capex+series("capitalized_interest")+series("lease")
            add(name,dict(drivers=old["assumptions"],wc=contribution,wc_anchor="TTM / FY25 / neutral",
                          refinance_pp=shock,full_year_rollover=True,tax_paid_equals_expense=True),
                ebit=ebit,profit_proxy=pretax-tax,cfo=cfo,purchases=capex,interest=interest,
                tax=tax,after_financing=cfo-fixed,wc_break_even=fixed-(cfo-contribution),
                net_debt_before_distributions=result["opening_net_debt_ex_lease"]-(cfo-fixed))
    elif t=="X5":
        require(facts["issued"]==sum(p["issued_by_isin"].values()) and
                facts["prior_own"]-facts["sold"]==facts["own"] and
                facts["issued"]-facts["own"]==facts["outstanding"] and
                facts["outstanding"]+facts["subsidiaries"]==p["dividend_count"] and
                series("cfo")==p["ttm"]["operating_cash_flow"])
        debt=json.loads(Path(__file__).with_name("x5_debt_research_2026_06_30.json").read_bytes())["current"]
        result.update(outstanding_at_period_end=facts["outstanding"],
                      historical_wc_neutral=p["cases"][1]["projected"]["residual"]-series("wc"),
                      limits="Dated IFRS 16 perimeter. No new M&A. Constant operating margins and investment intensity. No current share count.")
        growth=facts["revenue"][2]/facts["revenue"][1]-1
        tax_rate=1-series("profit")/series("pbt")
        for name,g,wc,shock in zip(names,(0,growth/2,growth),(-facts["wc"][2],0,facts["wc"][0]),(2,0,-2)):
            f=1+g
            extra=debt["short"]*shock/100
            ebit=series("ebit")*f
            pbt=series("pbt")+ebit-series("ebit")-extra
            cash_tax=series("tax")+(pbt-series("pbt"))*tax_rate
            cfo=series("pre_wc")*f+wc-series("interest")+series("received")-extra-cash_tax
            purchases=p["cases"][1]["projected"]["purchases"]*f
            lease=p["ttm"]["lease_principal"]*f
            add(name,dict(growth=g,wc=wc,wc_anchor="H1 reversal / neutral / FY25",tax_rate=tax_rate,
                          full_year_short_rollover_pp=shock,constant_nonoperating_except_repricing=True),
                revenue=series("revenue")*f,ebit=ebit,profit=pbt*(1-tax_rate),cash_tax=cash_tax,
                cfo=cfo,purchases=purchases,lease=lease,incremental_interest=extra,after_financing=cfo-purchases-lease)
        from .valuation_engine import retail_cash_sensitivity
        result["sensitivity"]=retail_cash_sensitivity(result)
    elif t=="RTKM":
        assets,cash,long,long_lease,short,short_lease=[cell("bs",n)[0] for n in (26,28,43,44,55,56)]
        gross,signed_cash,other,net=[cell("bridge",n)[0] for n in range(37,41)]
        require(facts["source"]["sha256"]==EXPECTED_SHA and round(short+long+long_lease+short_lease,3)==gross
                and signed_cash==-cash and other==assets and round(gross-cash-assets,3)==net)
        result.update(reconciled_net=net,net_ex_lease=round(short+long-cash-assets,3),
                      cash_only_net=round(gross-cash,3),debt_due_within_year=short,
                      current_lease_liability=short_lease,limits="Short balance is not a dated maturity schedule. No double deduction of leases.")
        for name,old,shock in zip(names,p["cases"],(2,0,-2),strict=True):
            remaining=float(old["projected"]["residual_after_lease"])-short*shock/100
            add(name,dict(operating_case=old["projected"],full_year_rollover_pp=shock),
                incremental_interest=short*shock/100,after_financing=remaining,
                minimum_external_funding_if_no_rollover=max(0,short-cash-float(old["projected"]["residual_after_lease"])))
    elif t=="MTSS":
        short,long,gross,cash,invest,net=[cell("debt",n)[0] for n in (5,6,7,9,10,14)]
        require(short+long==gross and gross-cash-invest==net and abs(sum(cell("maturities",5))*1000-gross)<1)
        group,telecom,fintech,op,capex,bank,bank_op,bank_profit=[sum(cell("operating",n)) for n in (5,6,13,25,29,36,37,39)]
        require(all(abs(round(values[0]/1000,1)+round(sum(values[1:])/1000,1)-p["ttm"][metric]) < 1e-8
                    for metric,values in (("oibda",cell("operating",25)),("revenue",cell("operating",5)))))
        recurring=sum(cell("pbt",23))+cell("gain",22)[0]
        result.update(group_revenue=group,telecom_revenue=telecom,fintech_revenue=fintech,
                      standalone_bank=dict(revenue=bank,oibda=bank_op,profit=bank_profit),
                      ttm_pbt_ex_sale=round(recurring,3),net_debt=net,
                      limits="Other segments and eliminations flat. No bank dividend or group cash conversion assumed. PBT excludes BIK gain only.")
        for name,sign in zip(names,(-1,0,1)):
            rev=group+sign*.05*(telecom+fintech)
            projected=rev*(op/group+sign*.01)
            extra=-sign*short*.02
            add(name,dict(telecom_and_fintech_growth_pct=sign*5,margin_pp=sign,short_repricing_pp=-sign*2,
                          fixed_depreciation_and_other_pbt=True,constant_capex=True),
                oibda=projected,pbt_ex_sale=recurring+projected-op-extra,capex=capex,
                before_tax_interest_wc_lease=projected-capex,net_debt_to_oibda=net/projected)
    elif t=="SBER":
        a,g=facts["actual"],facts["guidance"]
        result.update(end=g["period_end"],unit=a["unit"],capital_buffer_to_target_pp=round(
            a["capital_adequacy_N20_0_pct"]-g["group_N20_0_target_pct"],2),
            limits="Indexed release only. N20.0 target is not a legal minimum. RWA and distributable capital unknown. Risk expense includes revaluation.")
        # Keep the actual PBT reconciliation difference separate from credit costs.
        expenses=a["credit_quality_provisions_and_revaluation_expense"]
        other=a["profit_before_tax"]-a["operating_income_before_provisions"]+expenses+a["operating_expenses"]
        conversion=a["net_income"]/a["profit_before_tax"]
        for name,idx,cir,payout in zip(names,(0,2,3),(33,31.5,30),(30,50,50)):
            nii_case=p["calendar_2027"]["scenarios"][idx]
            growth=int(nii_case["assumed_change_in_average_earning_asset_base_pct"])/100
            nii=float(nii_case["conditional_annual_nii_billion_rub"])
            income=nii+(a["operating_income_before_provisions"]-a["net_interest_income"])*4/3
            provision=expenses*4/3*(1+growth)*g["cor_pct_approx"]/a["cor_pct"]
            pretax=income*(1-cir/100)-provision+other*4/3
            profit=pretax*conversion
            add(name,dict(earning_asset_growth=growth,nim_pct=g["annual_average_nim_pct_approx"],
                          cor_pct=g["cor_pct_approx"],cir_pct=cir,payout_pct=payout,
                          risk_expense_scales_with_cor_and_assets=True,annualized_other_income_flat=True,
                          net_to_pretax=conversion),nii=nii,risk_expense_proxy=provision,
                net_income_proxy=profit,conditional_payout=max(0,profit)*payout/100)
    elif t=="NVTK":
        ledger=json.loads(Path(__file__).with_name("nvtk_conditional_equity_evidence_2026_12_20.json").read_bytes())
        require(all(facts[k]==ledger["interim"][k] for k in ("ocf","capex"))
                and facts["gas_bcm"]==ledger["operations"]["gas_sales_billion_m3"]
                and facts["liquids_mt"]==ledger["operations"]["liquids_sales_million_tonnes"])
        base=p["ttm"]
        result.update(unit="billion RUB",limits="Joint proportional volume shock to both products. FX endpoints bound revenue translation only. No product weights, tax regime, JV payouts or refinancing schedule.")
        for name,sign,old in zip(names,(-1,0,1),p["cases"],strict=True):
            quantity=1+sign*.01
            price=1+sign*.05
            fx=1+sign*.05
            capex=old["projected"]["capex"]
            # Endpoints avoid inventing an export share. Do not layer on the old OCF shock.
            endpoints={}
            for exposure in (0,1):
                change=base["revenue"]*(quantity*price*(1+exposure*(fx-1))-1)
                flow=base["operating_cash_flow"]+change*.75
                endpoints["cash_after_capex_fx_share_"+str(exposure)]=flow-capex
            add(name,dict(common_sales_volume_factor=quantity,realized_price_factor=price,
                          rub_per_fx_factor=fx,hypothetical_marginal_tax=.25,
                          fixed_costs_wc_and_financing=True),capex=capex,**endpoints)
    elif t=="PLZL":
        release=json.loads(Path(__file__).with_name("plzl_delayed_distribution_evidence_2026_12_20.json").read_bytes())["release"]
        require(facts["production_koz"]==release["production_thousand_oz"] and facts["sold_koz"]==release["sales_thousand_oz"]
                and facts["tcc"]==release["tcc_usd_oz"] and facts["capex"]==release["capex_million_usd"])
        result.update(unit="million USD",reserve_life_reference_years=release["mine_life_reference_years"],
                      limits="JORC ore/throughput including Sukhoi Log at 2025 year end. No terminal extrapolation. Excludes stripping overlap risk, overhead, cash tax and debt service.")
        for name,production,old in zip(names,(2.5,2.55,2.6),p["cases"],strict=True):
            a=old["assumptions"]
            build=(production-a["sales_million_oz"])*a["tcc_usd_oz"]
            remaining=old["projected"]["spread_after_capex"]-build
            add(name,dict(production_moz=production,carry_2026_guidance_into_2027=True,
                          inventory_at_tcc=True,drivers=a),inventory_cash_use=build,
                before_tax_overhead_and_debt=remaining,
                breakeven_gold_before_tax_and_debt=a["tcc_usd_oz"]+(a["capex_million_usd"]+build)/a["sales_million_oz"])
    return result


def annual_cash_coverage(documents):
    """Two reported FY cash statements, constant currency only. No forward extrapolation."""
    rows={}
    for d in documents:
        m=d.get("normalized",{})
        if d.get("months")!=12 or d.get("archive_status")!="reproduced" or not {"cfo","cash_capex","fcf_proxy"}<=m.keys():
            continue
        if d["year"] in rows:
            return None
        rows[d["year"]]=d
    if set(rows)!={2024,2025}:
        return None
    if len({d["normalized"]["cfo"]["currency"] for d in rows.values()})!=1:
        return None
    values=[]
    for year in sorted(rows):
        doc=rows[year]
        m=doc["normalized"]
        cfo,cost,flow=[int(m[k]["amount"]) for k in ("cfo","cash_capex","fcf_proxy")]
        if cost<=0 or cfo-cost!=flow:
            return None
        values.append(dict(year=year,pdf=doc["pdf"],currency=m["cfo"]["currency"],cfo=cfo,
                           purchases=cost,gap=flow,coverage=round(cfo/cost,4)))
    return dict(observed=values,change_in_cfo=values[1]["cfo"]-values[0]["cfo"],
                change_in_purchases=values[1]["purchases"]-values[0]["purchases"],eligible=False)
