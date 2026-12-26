"""Read-only public-source pilot for three issuers; no scoring or valuation."""
import argparse
import hashlib
import json
from decimal import Decimal as D
from pathlib import Path

LEDGER_SHA="29808f46efbb08a358cdb1485eb2be972a673bf47ff1ad8d75c985997eca9c6c"
SPECS={
 "MRKV":("INN:6450925977","2026-09-30","07f12030a9e11e535f04faed520fd024e49c867b03943f2ae53e71b6857b037f"),
 "MSRS":("INN:5036065113","2026-09-30","6df251175834bb7e4cc52e08db9c06527e7055fba3b0eadc6b907f5dc32ec3c2"),
 "GMKN":("INN:8401005730","2026-06-30","4301079a5aa76b0513d3f229a4591e5f074e2765e0f41d921e461c14b85d4eb6"),
}
# New source figures are web-transcribed primary issuer releases, not newly downloaded raw files.
# MRKV: in RUB thousand, 2026 then 2025.
MRKV_9M={"revenue":(102814467,92165030),"transmission":(97396500,89215458),
 "connection":(4210373,1243586),"other_revenue":(1207594,1705986),"opex":(92860996,82378221),
 "operating_profit":(10566205,10286757),"period_profit":(7842134,7423740)}
MRKV_H1={"revenue":(71243842,59359850),"operating_profit":(9620567,6210119),"period_profit":(7257477,4468730)}
GMKN_9M={"nickel_tonnes":(146131,140405),"copper_ex_zabaykal_tonnes":(311777,313294),
 "copper_zabaykal_concentrate_tonnes":(55097,51940),"palladium_thousand_troy_oz":(1934,2016),
 "platinum_thousand_troy_oz":(472,484)}
SOURCES={
 "MRKV":[{"url":"https://www.rossetivolga.ru/ru/aktsioneram_i_investoram/irnovosti/irnovosti/?id=291","published":"2026-11-25","scope":"group IFRS 9M"},
 {"url":"https://www.rossetivolga.ru/ru/aktsioneram_i_investoram/irnovosti/irnovosti/?id=289","published":"2026-08-27","scope":"group IFRS H1"}],
 "MSRS":[{"url":"https://www.e-disclosure.ru/portal/files.aspx?id=5563&type=4","published":"2026-11-23","scope":"group IFRS 9M publication metadata; figures sourced from existing hash-pinned primary ledger"}],
 "GMKN":[{"url":"https://nornickel.ru/investors/disclosure/significant-facts/hmqlpoSxTU-CMABoCSljYRQ-B-B/","published":"2026-10-26","scope":"preliminary production 9M, separate Zabaykal"},
 {"url":"https://nornickel.ru/news-and-media/press-releases-and-news/sovet-direktorov-nornikelya-utverdil-byudzhet-na-2027-god/","published":"2026-12-18","scope":"management budget qualitative commentary; planned 270-day furnace/boiler overhaul beginning H2 2027"}]}
def s(x): return str(x)
def delta_pct(a,b):
    if b<=0: raise ValueError("nonpositive comparison")
    return s(((D(a)/D(b)-1)*100).quantize(D(".0001")))
def archive(ledger,ticker):
    issuer,period,pdf=SPECS[ticker]
    rows=[r for r in ledger["rows"] if r["issuer"]==issuer and r["effective_period"]==period]
    if len(rows)!=1: raise ValueError("issuer/period")
    row=rows[0]
    if row["current_reporting_scope"]["source_ref"]["pdf_sha256"]!=pdf: raise ValueError("report scope hash")
    packets=[x for x in row["evidence"] if x["module"]=="annual"]
    if len(packets)!=1 or packets[0]["unit"]!="RUB million": raise ValueError("annual unit")
    p=packets[0]
    if not any(x["pdf_sha256"]==pdf and x["period"]==period for x in p["source_refs"]): raise ValueError("source reference")
    return p["fields"],p["historical_ttm"],p["source_refs"]
def mrkv(fields,ttm):
    for i in range(2):
        if sum(MRKV_9M[k][i] for k in ("transmission","connection","other_revenue"))!=MRKV_9M["revenue"][i]:
            raise ValueError("revenue bridge")
    q3={k:[MRKV_9M[k][i]-MRKV_H1[k][i] for i in range(2)] for k in MRKV_H1}
    op_margin=[s((D(MRKV_9M["operating_profit"][i])/MRKV_9M["revenue"][i]*100).quantize(D(".0001"))) for i in range(2)]
    cfo,purchases=map(D,(ttm["cfo"],ttm["purchases"]))
    if cfo+purchases!=D(ttm["cfo_less_purchases"]): raise ValueError("TTM cash bridge")
    # Pure cost sensitivity, no tariff, volume or capex forecast.
    stress=D(MRKV_9M["operating_profit"][0])-D(MRKV_9M["opex"][0])*D(".05")
    return {"period":"9M2026/current, 9M2025/prior; Q3 derived by subtraction from H1",
       "amount_unit":"RUB thousand","data_9m_current_prior":MRKV_9M,"q3_current_prior":q3,
       "operating_margin_pct_current_prior":op_margin,
       "connection_share_of_revenue_growth_pct":s((D(MRKV_9M["connection"][0]-MRKV_9M["connection"][1])/D(MRKV_9M["revenue"][0]-MRKV_9M["revenue"][1])*100).quantize(D(".0001"))),
       "q3_operating_profit_growth_pct":delta_pct(*q3["operating_profit"]),
       "operating_profit_if_opex_plus_5pct_other_equal_thousand":s(stress),
       "historical_ttm_after_purchases_mln":s(cfo+purchases),
       "limitations":["Illustrative sensitivity, not forecast; IFRS reporting review not established; lease principal not captured; 2027 tariff, volume and capex not verified."]}
def msrs(fields,ttm):
    cfo,capex,long_adv,short_adv,lease=map(D,(ttm[k] for k in ("cfo","purchases","long_term_advances_received","short_term_advances_received","lease_principal")))
    net=cfo+capex
    if net!=D(ttm["cfo_less_purchases"]) or net+lease!=D(ttm["cfo_less_purchases_and_lease_principal"]) or net-long_adv-short_adv!=D(ttm["cfo_less_purchases_ex_customer_advance_changes"]): raise ValueError("TTM bridge")
    vals=[]
    for i in range(2):
        c,p,l,h,lp=map(D,[fields[k][i] for k in ("cfo","purchases","long_term_advances_received","short_term_advances_received","lease_principal")])
        if c+p!=D(fields["cfo_less_purchases"][i]) or c+p-l-h!=D(fields["cfo_less_purchases_ex_customer_advance_changes"][i]): raise ValueError("9M bridge")
        vals.append({"cfo":s(c),"purchases":s(p),"customer_advance_cash_changes":s(l+h),"after_purchases":s(c+p),"after_purchases_lease_principal":s(c+p+lp),"after_purchases_ex_advance_changes":s(c+p-l-h)})
    return {"period":"9M26/25 comparing native archived RUB statements; TTM to September 2026","amount_unit":"RUB million","interim_current_prior":vals,
       "historical_ttm":{"after_purchases":s(net),"after_purchases_lease_principal":s(net+lease),"advance_change":s(long_adv+short_adv),"after_purchases_ex_advance_changes":s(net-long_adv-short_adv)},
       "ttm_sensitivity_if_advance_support_absent_not_normalized_fcf":s(net-long_adv-short_adv),
       "limitations":["Sensitivity excludes two advance cash movement lines only, not normalized recurring FCF; cannot infer true cash generation without all working capital and tariff capex assumptions; review not established."]}
def gmkn(fields,ttm):
    cfo,capex,interest,lease=map(D,(ttm[k] for k in ("cfo","purchases","financing_interest","lease_principal")))
    if cfo+capex+interest+lease!=D(ttm["cfo_less_purchases_and_financing_payments"]): raise ValueError("TTM financing bridge")
    return {"period":"production 9M26/25, financial cash context H1/TTM to June 2026",
        "production_current_prior":GMKN_9M,
        "production_growth_pct":{k:delta_pct(*v) for k,v in GMKN_9M.items()},
        "copper_total_incl_zabaykal_tonnes_current_prior":[sum(GMKN_9M[k][i] for k in ("copper_ex_zabaykal_tonnes","copper_zabaykal_concentrate_tonnes")) for i in range(2)],
        "historical_ttm_cash_mln":{"cfo":s(cfo),"after_purchases":s(cfo+capex),"after_purchases_financing_interest_and_lease":s(cfo+capex+interest+lease)},
        "management_2027_plan":{"planned_overhaul_days":270,"start":"H2 2027","quantified_production_impact":None},
        "limitations":["Preliminary output is not sales; no commodity price/FX assumptions; no inferred realized prices or unit revenue. Restricted reporting basis, annual/interim perimeter may differ. No forecast of repair impact."]}
def report(raw):
    if hashlib.sha256(raw).hexdigest()!=LEDGER_SHA: raise ValueError("ledger hash")
    ledger=json.loads(raw)
    result={"research_only":True,"trading_enabled":False,"as_of":"2026-12-26","source_mode":"primary release web transcription plus existing hash-verified primary archive ledger","issuers":{}}
    for ticker,calc in (("MRKV",mrkv),("MSRS",msrs),("GMKN",gmkn)):
        fields,ttm,refs=archive(ledger,ticker)
        result["issuers"][ticker]={"facts":calc(fields,ttm),"primary_refs":SOURCES[ticker],
          "archive_refs":refs,"fair_value":None,"expected_stock_return":None,"valuation_packet_ready":False}
    return result
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    a=parser.parse_args()
    value=(json.dumps(report(a.ledger.read_bytes()),ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
    if a.output.exists():
        if a.output.read_bytes()!=value: raise ValueError("existing conflicting snapshot")
    else:
        with a.output.open("xb") as f: f.write(value)
    print("Three-issuer research SHA256",hashlib.sha256(value).hexdigest())
if __name__=="__main__": main()
