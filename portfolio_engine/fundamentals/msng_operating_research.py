"""MSNG matched 9M operating and fuel sensitivity, separate from valuation."""
import argparse
import hashlib
import json
from decimal import Decimal as D
from pathlib import Path
from datetime import date

ASOF="2026-12-26"
LEDGER_SHA="29808f46efbb08a358cdb1485eb2be972a673bf47ff1ad8d75c985997eca9c6c"
PDF_SHA="bba6808bc046490d7bfebe75b33ae1831c259531048dbf2736a8082cd991f34e"
ISSUER="INN:7705035012"
SOURCES={
 "statements":{"url":"https://www.mosenergo.ru/d/textpage/ce/206/fs_me_2609ru.pdf","published":"2026-11-02","notes":"13,14; comparative restated; issuer PDF web transcription; raw direct URL not obtained"},
 "archive":{"url":"https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1949042","pdf_sha256":PDF_SHA,"note":"same period archived cash statement and scope, separately hash verified"},
 "release":{"url":"https://www.mosenergo.ru/press/news/2026/11/813/","published":"2026-11-02","notes":"group P&L, operating profit and EBITDA"},
 "operations":{"url":"https://www.mosenergo.ru/press/news/2026/10/806/","published":"2026-10-21","notes":"parent operational quantities; not group sold volumes; source search excerpt reviewed, cross-reference date from contemporaneous release"}
}
# Revenue and expenses in RUB million. Expense amounts are positive here.
CURRENT={"power_capacity":132353,"heat":89801,"other":3070,"revenue":225224,"fuel":150989,"opex":220344,"operating_profit":3253}
PRIOR={"power_capacity":121205,"heat":69270,"other":2911,"revenue":193386,"fuel":124593,"opex":185082,"operating_profit":7147}
SHOCKS={
 "stress":{"power_capacity":"-.03","heat":"-.07","other":"0","fuel":".15","other_opex":".10"},
 "base":{"power_capacity":".05","heat":".03","other":".05","fuel":".10","other_opex":".06"},
 "upside":{"power_capacity":".10","heat":".10","other":".05","fuel":".05","other_opex":".04"},
}
def n(x): return D(str(x))
def data(d):
    if set(d)!=set(CURRENT) or any(type(v) is not int or v<0 for v in d.values()):
        raise ValueError("invalid operating data")
    if sum(d[k] for k in ("power_capacity","heat","other"))!=d["revenue"] or d["fuel"]>d["opex"]:
        raise ValueError("operating bridge mismatch")
    return {k:n(v) for k,v in d.items()}
def calculate(current,prior,review_day=ASOF):
    if not date.fromisoformat("2026-11-02")<=date.fromisoformat(review_day)<date(2027,1,1):
        raise ValueError("vintage boundary")
    c,p=data(current),data(prior)
    residual=c["operating_profit"]-c["revenue"]+c["opex"]
    other_opex=c["opex"]-c["fuel"]
    rows={}
    for name,shock in SHOCKS.items():
        revenue=sum(c[k]*(1+n(shock[k])) for k in ("power_capacity","heat","other"))
        fuel=c["fuel"]*(1+n(shock["fuel"]))
        other=other_opex*(1+n(shock["other_opex"]))
        rows[name]={"scenario_changes_fraction":shock,"revenue_mln":str(revenue),"fuel_mln":str(fuel),
            "other_opex_mln":str(other),"operating_profit_proxy_mln":str(revenue-fuel-other+residual)}
    cost_shock=c["fuel"]*D(".05")
    return {"period":"9M2026 vs restated 9M2025","currency":"RUB million","current":current,"prior":prior,
            "fuel_cost_change_mln":str(c["fuel"]-p["fuel"]),
            "opex_change_mln":str(c["opex"]-p["opex"]),
            "fuel_fraction_of_opex_change":str((c["fuel"]-p["fuel"])/(c["opex"]-p["opex"])),
            "fuel_fraction_of_current_opex":str(c["fuel"]/c["opex"]),
            "fuel_only_5pct_increment_mln":str(cost_shock),
            "fuel_only_5pct_operating_profit_proxy_mln":str(c["operating_profit"]-cost_shock),
            "revenue_increment_required_to_break_even_mln":str(max(D(0),cost_shock-c["operating_profit"])),
            "residual_other_operating_net_held_fixed_mln":str(residual),
            "scenarios":{"status":"illustrative_unweighted_shocks_not_calibrated_forecast","target":"9M2027","base_anchor":"matched_9M2026","rows":rows,"naive_flat_operating_profit_mln":str(c["operating_profit"])}}
def report(ledger):
    rows=[r for r in ledger["rows"] if r["issuer"]==ISSUER and r["effective_period"]=="2026-09-30"]
    if len(rows)!=1: raise ValueError("issuer/period")
    row=rows[0]
    if row["current_reporting_scope"]["source_ref"]["pdf_sha256"]!=PDF_SHA:
        raise ValueError("reviewed primary scope mismatch")
    packets=[e for e in row["evidence"] if e["module"]=="annual"]
    if len(packets)!=1 or packets[0]["unit"]!="RUB million":
        raise ValueError("cash packet/unit")
    cash=packets[0]["historical_ttm"]
    if (cash["cfo_less_purchases"],cash["cfo_less_purchases_and_lease_principal"])!=("-13599","-13936"):
        raise ValueError("cash packet revision")
    return {"research_only":True,"trading_enabled":False,"ticker":"MSNG","as_of":ASOF,"sources":SOURCES,
       "issuer_reporting_verified_raw_on_new_source":False,
       "operating_bridge":calculate(CURRENT,PRIOR),
       "parent_operational_quantities":{"electricity_produced_bln_kwh_9m26":"45.22","9m25_electricity_produced_bln_kwh":"46.55","heat_dispatched_mln_gcal_9m26":"56.3","9m25_heat_dispatched_mln_gcal":"50.9"},
       "archived_cash_ttm_mln":{"cfo":cash["cfo"],"purchases":cash["purchases"],"after_purchases":cash["cfo_less_purchases"],"after_lease":cash["cfo_less_purchases_and_lease_principal"]},
       "fair_value":None,"expected_stock_return":None,
       "limitations":["Physical parent volumes are not group sales; no realized price inferred, power and capacity are combined.",
       "Accounting policy change in 2026: matched restated comparative; no mixed-basis earnings TTM.",
       "Source reviewed via publicly available web transcription; new direct HTML/PDF requests returned 403, not bypassed.",
       "Fuel shock holds other variables fixed; scenario profit proxy excludes tax/financing/working capital and does not predict stock prices."]}
def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--ledger",type=Path,required=True);a.add_argument("--output",type=Path,required=True)
    p=a.parse_args();raw=p.ledger.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=LEDGER_SHA:raise ValueError("ledger hash")
    result=report(json.loads(raw))
    value=(json.dumps(result,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
    if p.output.exists() and p.output.read_bytes()!=value:raise ValueError("existing conflicting snapshot")
    if not p.output.exists():p.output.write_bytes(value)
    print("MSNG",result["operating_bridge"]["fuel_cost_change_mln"],result["operating_bridge"]["fuel_only_5pct_operating_profit_proxy_mln"],hashlib.sha256(value).hexdigest())
if __name__=="__main__":main()
