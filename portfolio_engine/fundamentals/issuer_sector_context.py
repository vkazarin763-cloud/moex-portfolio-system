"""Sector transmission map, not a forecast or trading signal."""
import json
import math
from hashlib import sha256
from datetime import datetime, date
from urllib.parse import urlsplit
from pathlib import Path

# Author-defined economic channels; no estimated coefficients or historical fitting.
CHANNELS={
 "SBER":[("key_rate","Repricing of assets and liabilities; direction depends on duration and deposit mix."),("credit_cost", "Credit losses and capital consumption."),("bank_capital","Capital buffer and distribution constraints.")],
 "GMKN":[("USD_RUB_official","Translation of export revenue and foreign-currency costs; net exposure unknown."),("copper_price","Realized copper prices and sales mix."),("nickel_price","Realized nickel prices and volumes."),("palladium","Official reference price, not realized export price."),("platinum","Official reference price, not realized export price.")],
 "PHOR":[("USD_RUB_official","Export revenue and imported input costs; net exposure unknown."),("key_rate","Refinancing costs depend on debt structure."),("dap_price","World DAP benchmark; product mix and export discounts matter."),("urea_price","World urea benchmark; indirect nitrogen fertilizer market context."),("phosphate_rock_price","World phosphate rock benchmark; vertically integrated cost exposure differs."),("input_cost","Sulfur, ammonia, gas and logistics costs.")],
 "MTSS":[("key_rate","Debt refinancing and financial services; separate telecom and bank exposures."),("consumer_demand","Subscriber spending and equipment demand.")],
 "NVTK":[("USD_RUB_official","Export revenue and foreign-currency obligations."),("gas_europe_price","European gas benchmark; not the issuer realized price."),("lng_japan_price","Japanese LNG benchmark; contract pricing may differ."),("brent_price","Oil benchmark; indirect reference for oil-linked contracts, not assumed exposure."),("export_volume","Export volumes and logistics constraints.")],
 "PLZL":[("gold","Official RUB gold reference, not realized price."),("USD_RUB_official","Currency mismatch between revenue and costs."),("unit_cost","Mining cash cost per ounce and grades.")],
 "YDEX":[("consumer_demand","Advertising, commerce and mobility demand."),("key_rate","Fintech funding and discount rates; net impact uncertain.")],
 "X5":[("key_rate","Debt and lease financing costs."),("food_inflation","Nominal sales versus real volume and gross margin."),("consumer_demand","Basket mix, volumes and price sensitivity.")]
}
COMMODITY_UNITS={"copper_price":"$/mt","nickel_price":"$/mt","dap_price":"$/mt",
 "urea_price":"$/mt","phosphate_rock_price":"$/mt","gas_europe_price":"$/mmbtu",
 "lng_japan_price":"$/mmbtu","brent_price":"$/bbl"}

def load_commodities(refresh):
    try:
        d=json.loads(Path("worldbank_commodity_snapshot.json").read_text())
        if d.get("research_only") is not True or d.get("trading_enabled") is not False:
            raise ValueError("Non-research commodity source")
        today=datetime.fromisoformat(refresh["observed_at"]).date()
        if datetime.fromisoformat(d["observed_at"]).date()!=today:
            raise ValueError("Commodity observation not same-day")
        rows=d["rows"]
        if len({r["metric"] for r in rows})!=len(rows): raise ValueError("Duplicate commodity metrics")
        result={}
        for r in rows:
            key=r["metric"]
            end=date.fromisoformat(r["period_end"])
            if (r.get("status")=="monthly_reference" and key in COMMODITY_UNITS
                and r.get("unit")==COMMODITY_UNITS[key] and 0<=(today-end).days<=62
                and end.replace(day=1)<today.replace(day=1)
                and isinstance(r["value"],(int,float)) and not isinstance(r["value"],bool)
                and math.isfinite(r["value"]) and r["value"]>0
                and urlsplit(r["source_url"]).hostname in {"thedocs.worldbank.org","pubdocs.worldbank.org","www.worldbank.org"}
                and r["source_sha256"]==d["source_sha256"]):
                result[key]=r
        return result,{"status":"observed" if result else "unavailable","errors":d.get("errors",[]),"count":len(result)}
    except (OSError,ValueError,TypeError,KeyError) as e:
        return {},{"status":"unavailable","error_type":type(e).__name__,"count":0}

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    refresh=json.loads(raw)
    if refresh.get("research_only") is not True or refresh.get("trading_enabled") is not False:
        raise ValueError("Research-only input required")
    if {p["ticker"] for p in refresh["profiles"]}!=set(CHANNELS):
        raise ValueError("Issuer coverage mismatch")
    macro=refresh.get("macro_refresh") or {}
    valid=(macro.get("complete") is True and not macro.get("errors") and refresh.get("collectors",{}).get("macro")=="success")
    observations={r["metric"]:r for r in macro.get("rows",[])} if valid else {}
    commodities,commodity_status=load_commodities(refresh)
    rows=[]
    for ticker,channels in CHANNELS.items():
        for metric,mechanism in channels:
            observation=observations.get(metric) or commodities.get(metric)
            rows.append({"ticker":ticker,"factor":metric,"mechanism":mechanism,
                "status":("monthly_worldbank_reference" if metric in commodities else "official_reference_observed") if observation else "source_required",
                "observation":observation,"economic_effect_verified":False})
    out={"research_only":True,"trading_enabled":False,"observed_at":refresh["observed_at"],
         "source_sha256":sha256(raw).hexdigest(),"rows":rows,"commodity_collection":commodity_status,"limitations":["Channels are hypotheses, not causal estimates.",
         "World Bank completed-month benchmarks are not real-time quotes or issuer realized prices.",
         "Missing sector observations are not zero and are not filled from stale data.",
         "No forecast, ranking, historical fitting or orders."]}
    Path("issuer_sector_context.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("SECTOR_COMMODITY_STATUS",json.dumps(commodity_status))
    print("SECTOR_COVERAGE",len(CHANNELS),len(rows),sum(r["observation"] is not None for r in rows))
if __name__=="__main__":
    main()
