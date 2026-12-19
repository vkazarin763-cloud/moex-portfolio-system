"""Sector transmission map, not a forecast or trading signal."""
import json
from pathlib import Path

# Author-defined economic channels; no estimated coefficients or historical fitting.
CHANNELS={
 "SBER":[("key_rate","Repricing of assets and liabilities; direction depends on duration and deposit mix."),("credit_cost", "Credit losses and capital consumption."),("bank_capital","Capital buffer and distribution constraints.")],
 "GMKN":[("USD_RUB_official","Translation of export revenue and foreign-currency costs; net exposure unknown."),("copper_price","Realized copper prices and sales mix."),("nickel_price","Realized nickel prices and volumes."),("palladium","Official reference price, not realized export price."),("platinum","Official reference price, not realized export price.")],
 "PHOR":[("USD_RUB_official","Export revenue and imported input costs; net exposure unknown."),("key_rate","Refinancing costs depend on debt structure."),("fertilizer_price","Realized fertilizer prices by product and destination."),("input_cost","Sulfur, ammonia, gas and logistics costs.")],
 "MTSS":[("key_rate","Debt refinancing and financial services; separate telecom and bank exposures."),("consumer_demand","Subscriber spending and equipment demand.")],
 "NVTK":[("USD_RUB_official","Export revenue and foreign-currency obligations."),("gas_price","Realized gas and LNG prices depend on contract terms."),("export_volume","Export volumes and logistics constraints.")],
 "PLZL":[("gold","Official RUB gold reference, not realized price."),("USD_RUB_official","Currency mismatch between revenue and costs."),("unit_cost","Mining cash cost per ounce and grades.")],
 "YDEX":[("consumer_demand","Advertising, commerce and mobility demand."),("key_rate","Fintech funding and discount rates; net impact uncertain.")],
 "X5":[("key_rate","Debt and lease financing costs."),("food_inflation","Nominal sales versus real volume and gross margin."),("consumer_demand","Basket mix, volumes and price sensitivity.")]
}
def main():
    refresh=json.loads(Path("issuer_information_refresh.json").read_text())
    if refresh.get("research_only") is not True or refresh.get("trading_enabled") is not False:
        raise ValueError("Research-only input required")
    if {p["ticker"] for p in refresh["profiles"]}!=set(CHANNELS):
        raise ValueError("Issuer coverage mismatch")
    macro=refresh.get("macro_refresh") or {}
    valid=(macro.get("complete") is True and not macro.get("errors") and refresh.get("collectors",{}).get("macro")=="success")
    observations={r["metric"]:r for r in macro.get("rows",[])} if valid else {}
    rows=[]
    for ticker,channels in CHANNELS.items():
        for metric,mechanism in channels:
            observation=observations.get(metric)
            rows.append({"ticker":ticker,"factor":metric,"mechanism":mechanism,
                "status":"official_reference_observed" if observation else "source_required",
                "observation":observation,"economic_effect_verified":False})
    out={"research_only":True,"trading_enabled":False,"observed_at":refresh["observed_at"],
         "rows":rows,"limitations":["Channels are hypotheses, not causal estimates.",
         "Missing sector observations are not zero and are not filled from stale data.",
         "No forecast, ranking, historical fitting or orders."]}
    Path("issuer_sector_context.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("SECTOR_COVERAGE",len(CHANNELS),len(rows),sum(r["observation"] is not None for r in rows))
if __name__=="__main__":
    main()
