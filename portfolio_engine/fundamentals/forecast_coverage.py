"""Join annual projection readiness to the issuer research universe, without valuation promotion."""
import json
from pathlib import Path
from collections import Counter
from hashlib import sha256
def load(path):
    raw=Path(path).read_bytes(); d=json.loads(raw)
    if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Research scope")
    return d,sha256(raw).hexdigest()
def main():
    q,qh=load("valuation_analyst_queue.json")
    f,fh=load("annual_cash_forecast.json")
    if f.get("promotion_allowed") is not False: raise ValueError("Forecast promotion")
    forecasts={}
    for r in f["rows"]:
        t=r["ticker"]
        if t in forecasts or r.get("promotion_allowed") is not False: raise ValueError("Forecast identity or promotion")
        forecasts[t]=r
    rows=[]; seen=set(); keys=set()
    for r in q["rows"]:
        if r["issuer_key"] in keys: raise ValueError("Duplicate issuer")
        keys.add(r["issuer_key"])
        matches=[t for t in r["tickers"] if t in forecasts]
        if len(matches)>1: raise ValueError("Ambiguous forecast")
        x=forecasts[matches[0]] if matches else None
        if x:
            if matches[0] in seen: raise ValueError("Duplicate forecast match")
            seen.add(matches[0])
        status=x["forecast_status"] if x else "annual_forecast_inputs_not_assembled"
        rows.append({"issuer_key":r["issuer_key"],"tickers":r["tickers"],"forecast_status":status,
          "forecast_ticker":x["ticker"] if x else None,"basis_period_end":x.get("basis_period_end") if x else None,
          "next_action":"review_numeric_assumptions_and_debt_scope" if x and x.get("scenarios") else "collect_comparable_annual_drivers" if x else r["route"],
          "missing_forecast_inputs":x.get("missing_inputs",[]) if x else None,
          "valuation_missing_inputs":r["missing_inputs"],"promotion_allowed":False,"fair_value":None,"investment_signal":None})
    if seen!=set(forecasts): raise ValueError("Unmatched forecast")
    counts=dict(Counter(r["forecast_status"] for r in rows))
    out={"research_only":True,"trading_enabled":False,"source_sha256":{"queue":qh,"forecast":fh},"counts":counts,"rows":rows}
    Path("forecast_coverage.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("FORECAST_COVERAGE",json.dumps(counts),flush=True)
if __name__=="__main__": main()
