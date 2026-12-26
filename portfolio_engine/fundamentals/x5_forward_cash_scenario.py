"""X5: source-backed operating cash scenario, never a fair-value target.

The inputs below are a dated human-readable primary-site transcription.
Issuer raw bytes were not independently hashed in this review. A retained
net cash residual is not FCFE, and dividends need not equal cash residual.
"""
import argparse
from decimal import Decimal as D
from pathlib import Path
from .research_overview import extension
from .forecast_registry import atomic_new
from .valuation_engine import discounted_cash

FACTS = dict(
    review_date="2026-12-26",
    status="issuer_web_pdf_text_and_disclosure_reviewed_no_new_raw_hash",
    sources=dict(
        financials="https://www.x5.ru/api/news/x5-reports-13-0-net-sales-growth-in-q3-2026/media/1ea09041-30c3-4161-9282-a981eac304c5#page=10",
        debt="https://www.x5.ru/api/news/x5-reports-13-0-net-sales-growth-in-q3-2026/media/1ea09041-30c3-4161-9282-a981eac304c5#page=12",
        capital="https://www.x5.ru/ru/investors/shares/",
        dividends="https://x5.ru/ru/investors/dividends/",
        votes="https://www.e-disclosure.ru/portal/event.aspx?EventId=4eujL057RkGMwnZchL7U9Q-B-B",
        rate="https://cbr.ru/hd_base/zcyc_params/"),
    period_end="2026-09-30", scope="consolidated_pre_IFRS16", unit="million RUB",
    revenue=3791522, ocf_before_wc=223666, signed_wc=2527, net_interest_tax_paid=64418,
    adjusted_ocf=161775, adjusted_investment_outflow=143520,
    total_debt_pre_ifrs16=429703, short_debt_pre_ifrs16=169518, long_debt_pre_ifrs16=260185,
    net_debt_pre_ifrs16=361104,
    isin="RU000A108X38", issued_ordinary=271572872,
    voting_count=245996950, voting_date="2026-11-30",
    dividend_rub=204, dividend_total_rub=50183377800, dividend_record_date="2026-12-11",
    dividend_declared_from_current_and_retained_profit=True,
    debt_snapshot_not_current=True, current_outstanding_verified=False,
    rate_10y_pct="17.56", rate_date="2026-12-18")

def money(x):
    return str(x.quantize(D("0.01")))

def audit(a):
    if (a["scope"]!="consolidated_pre_IFRS16" or a["unit"]!="million RUB" or a["period_end"]!="2026-09-30"
            or a["isin"]!="RU000A108X38" or a["current_outstanding_verified"] is not False):
        raise ValueError("basis or claims mismatch")
    if a["ocf_before_wc"]+a["signed_wc"]-a["net_interest_tax_paid"]!=a["adjusted_ocf"]:
        raise ValueError("cash reconciliation")
    if a["short_debt_pre_ifrs16"]+a["long_debt_pre_ifrs16"]!=a["total_debt_pre_ifrs16"]:
        raise ValueError("gross debt reconciliation")
    if not 0<=a["net_debt_pre_ifrs16"]<=a["total_debt_pre_ifrs16"]:
        raise ValueError("net debt reconciliation")
    counts=(a["issued_ordinary"],a["voting_count"])
    if any(type(x) is not int or x<=0 for x in counts) or counts[0]<=counts[1]:
        raise ValueError("distinct positive issued and voting reference bases required")
    if a["dividend_total_rub"] != a["dividend_rub"]*counts[1]:
        raise ValueError("dividend / vote reference discrepancy")
    if a["revenue"]<=0 or a["adjusted_investment_outflow"]<=0 or a["adjusted_ocf"]<=0:
        raise ValueError("missing positive historical metrics")
    return D(a["adjusted_ocf"]-a["adjusted_investment_outflow"])

def report(facts=None):
    a=FACTS if facts is None else facts
    # This first scenario supports only the reviewed dated packet. Do not silently use user supplied facts.
    residual=audit(a)
    if a!=FACTS:
        raise ValueError("review a new evidence packet separately")
    target, _=extension()
    if target["target"]!={"ticker":"X5","metric":"revenue","scope":"consolidated_group_pre_IFRS16",
                           "unit":"million","currency":"RUB","start":"2026-01-01","end":"2026-12-31"}:
        # Some framework versions keep period metadata elsewhere. Match source exactly below.
        t=target["target"]
        if (t["ticker"],t["metric"],t["scope"],t["unit"],t["currency"],t["start"],t["end"])!=(
                "X5","revenue","consolidated_group_pre_IFRS16","million","RUB","2026-01-01","2026-12-31"):
            raise ValueError("V2 revenue scope")
    revenue=D(a["revenue"])
    historical=dict(ocf_margin=D(a["ocf_before_wc"])/revenue,wc_margin=D(a["signed_wc"])/revenue,
                    interest_tax_margin=D(a["net_interest_tax_paid"])/revenue,
                    investment_margin=D(a["adjusted_investment_outflow"])/revenue)
    case_specs=[
        ("stress","low","0.06","0.052","-0.003","0.02","0.045","0.07","0.04"),
        ("reference","base","0.10",str(historical["ocf_margin"]),str(historical["wc_margin"]),
         str(historical["interest_tax_margin"]),str(historical["investment_margin"]),"0.05","0.06"),
        ("upside","high","0.14","0.065","0.003","0.014","0.035","0.03","0.08")]
    rows=[]
    for case,anchor,rev_g,ocf,wc,interest,invest,prem,g in case_specs:
        ri=D(target[anchor])*(1+D(rev_g))
        margins=list(map(D,[ocf,wc,interest,invest]))
        ocf_m,wc_m,interest_m,invest_m=margins
        cash_residual=ri*(ocf_m+wc_m-interest_m-invest_m)
        r=D(a["rate_10y_pct"])/100+D(prem)
        row=dict(case=case,assumptions=dict(FY2026_V2_anchor=anchor, FY2027_revenue_growth=rev_g,
                ocf_before_wc_ratio=ocf, signed_wc_ratio=wc, interest_tax_outflow_ratio=interest,
                investing_outflow_ratio=invest,equity_premium=prem,discount_rate=str(r),
                terminal_cash_growth=g,positive_residual_distribution_assumption="100% hypothetical"),
             FY2027_revenue_million=money(ri),cash_after_investing_before_debt_service_million=money(cash_residual),
             status="withheld_negative_residual",conditional_distribution_PV_million=None,
             normalization_rub_per_issued_share=None,normalization_rub_per_voting_count=None)
        if cash_residual>0:
            # Three identical year-end hypothetical distributions then a growing terminal distribution.
            p,t=discounted_cash([cash_residual]*3,r,terminal_next=cash_residual*(1+D(g)),growth=D(g))
            pv=p+t
            row.update(status="conditional_PV_if_residual_fully_distributed",
                 conditional_distribution_PV_million=money(pv), terminal_fraction=money(t/pv),
                 normalization_rub_per_issued_share=money(pv*10**6/D(a["issued_ordinary"])),
                 normalization_rub_per_voting_count=money(pv*10**6/D(a["voting_count"])))
        rows.append(row)
    return dict(research_only=True,trading=False,eligible=False,ticker="X5",verified_fair_value=None,
        actual_facts=a,V2_registration=target["registered"],V2_inputs={k:target[k] for k in ("low","base","high")},
        historical_residual_million=money(residual),
        historical_margins={k:money(100*v) for k,v in historical.items()},
        issued_less_voting=a["issued_ordinary"]-a["voting_count"],cases=rows,
        limitations=["V2 FY26 revenue is an unfinished-period nowcast, all 2027 inputs are analyst scenarios.",
           "Pre-IFRS16 adjusted OCF already includes lease scope and interest/tax; no mixing IFRS16 data.",
           "Investing outflow is not just CAPEX. Residual excludes financing, debt maturity/refinancing and other claims.",
           "Do not subtract net debt again from post-interest cash; no proven FCFE, no forecast dividend, no equity target.",
           "Issued shares and dated voting/dividend bases independently sourced but not current diluted/outstanding rights.",
           "The 18 Dec 10y rate is a dated anchor, not current live yield. Equity premiums and terminal growth hypothetical."],
        still_required=["latest consolidated owner claims and precise outstanding treasury share rights",
           "source-backed FY26 actual and FY27 cash forecast including inventory and payable assumptions",
           "full debt redemptions/refinancing and interest rates after 30 Sep; other senior and minority claims",
           "verified distributable cash and dividend policy constraints including legal reserve requirements"])

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    r=report()
    atomic_new(args.output,r)
    print("X5 historical residual (RUB m)",r["historical_residual_million"],"issued-voting",r["issued_less_voting"])
    print("X5 scenarios",r["cases"])

if __name__=="__main__":
    main()
