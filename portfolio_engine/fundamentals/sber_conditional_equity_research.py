"""Conditional three-period bank dividend valuation, research only."""
import json
from datetime import datetime,date,timezone
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only inputs required")
    return d

def n(v):
    x=D(str(v))
    if not x.is_finite(): raise ValueError("Nonfinite input")
    return x

def fmt(v):
    return str(v.quantize(D(".01")))

def model(book,scenario,yield_pct):
    roe,payout,terminal_roe,g,r=(
        n(scenario["annual_model_roe_pct"])/100,
        n(scenario["annual_payout_pct"])/100,
        n(scenario["terminal_model_roe_pct"])/100,
        n(scenario["terminal_book_growth_pct"])/100,
        (yield_pct+n(scenario["risk_premium_pp"]))/100)
    if not (book>0 and 0<roe<1 and 0<payout<1 and 0<g<r<1 and 0<terminal_roe<1):
        raise ValueError("Invalid scenario")
    # ROE on average modeled equity, clean surplus, no share issuance.
    # B1 = B0 + (1-p)*E; E = ROE*(B0+B1)/2.
    b=book; dividends=[]; pv=D(0)
    for year in range(1,4):
        earnings=roe*b/(1-roe*(1-payout)/2)
        dividend=earnings*payout
        closing=b+earnings-dividend
        pv+=dividend/(1+r)**year
        dividends.append({"period":year,"opening_book_rub":fmt(b),
            "model_earnings_rub_per_share":fmt(earnings),
            "conditional_dividend_rub_per_share":fmt(dividend),
            "closing_book_rub":fmt(closing)})
        b=closing
    terminal_earnings=b*terminal_roe*(1+g/2)
    terminal_dividend=terminal_earnings-b*g
    terminal_payout=terminal_dividend/terminal_earnings
    if not 0<terminal_payout<1: raise ValueError("Inconsistent terminal reinvestment")
    terminal_value=terminal_dividend/(r-g)
    pv_terminal=terminal_value/(1+r)**3
    total=pv+pv_terminal
    return {"scenario":scenario,"discount_rate_pct":fmt(r*100),
        "periods":dividends,"terminal_payout_pct":fmt(terminal_payout*100),
        "terminal_first_dividend_rub":fmt(terminal_dividend),
        "pv_explicit_dividends_rub":fmt(pv),"pv_terminal_rub":fmt(pv_terminal),
        "terminal_share_of_value_pct":fmt(pv_terminal/total*100),
        "conditional_normalized_value_rub_per_share":fmt(total),
        "conditional_value_to_starting_book":fmt(total/book)}

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    refresh=load("issuer_information_refresh.json")
    valuation=load("issuer_valuation_research.json")
    h=sha256(raw).hexdigest()
    if valuation["source_sha256"]!=h or valuation["observed_at"]!=refresh["observed_at"]:
        raise ValueError("Snapshot mismatch")
    path=Path(__file__).with_name("sber_conditional_equity_evidence_2026_12_20.json")
    evidence=load(path)
    actual=evidence["actual"]; strategy=evidence["strategy"]; rate=evidence["rate"]
    now=datetime.now(timezone.utc)
    observed=datetime.fromisoformat(refresh["observed_at"])
    if date.fromisoformat(evidence["review_date"])>now.date(): raise ValueError("Future review")
    if evidence["ticker"]!="SBER" or actual["period_end"]!="2026-09-30":
        raise ValueError("Source scope mismatch")
    if not 0<=(observed.date()-date.fromisoformat(rate["effective_date"])).days<=7:
        raise ValueError("Rate outside dated research window")
    if rate["maturity_years"]!=10: raise ValueError("Wrong rate maturity")
    p=[p for p in valuation["profiles"] if p["ticker"]=="SBER"]
    if len(p)!=1: raise ValueError("Missing Sber profile")
    classes=p[0]["classes"]
    if len(classes)!=2 or {c["ticker"] for c in classes}!={"SBER","SBERP"}:
        raise ValueError("Incomplete market context")
    book=n(actual["book_value_per_share_rub"])
    rows=[model(book,s,n(rate["yield_pct"])) for s in evidence["scenarios"]]
    if len(rows)!=3 or len({r["scenario"]["id"] for r in rows})!=3:
        raise ValueError("Scenario coverage mismatch")
    center=[r for r in rows if r["scenario"]["id"]=="strategy_reference"][0]
    if (n(center["scenario"]["annual_model_roe_pct"])!=n(strategy["annual_roe_target_min_pct"])
        or n(center["scenario"]["annual_payout_pct"])!=n(strategy["payout_target_pct"])):
        raise ValueError("Strategy reference discrepancy")
    out={"research_only":True,"trading_enabled":False,"ticker":"SBER",
         "source_sha256":h,"observed_at":refresh["observed_at"],"analysis_created_at":now.isoformat(),
         "ledger_sha256":sha256(path.read_bytes()).hexdigest(),"source_evidence":evidence,
         "status":"conditional_normalized_dividend_model_not_current_fair_value",
         "normalized_opening_book_rub_per_share":str(book),
         "dated_market_context":classes,"scenarios":rows,"current_fair_value":None,
         "limitations":evidence["limitations"]+[
           "Clean-surplus roll-forward ignores OCI, other capital changes and dilution.",
           "Dividend cash is treated as paid at each modeled year-end, not the actual payment schedule.",
           "Terminal growth determines retention from terminal modeled ROE, not an extrapolation of the initial payout.",
           "No current price upside, class-specific rights adjustment, expected return, or investment decision."]}
    Path("sber_conditional_equity_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Sber conditional normalized equity valuation","Opening book reference: "+str(book)+" RUB/share (30 September 2026).",
           "| Scenario | Model ROE | Payout | Discount rate | Conditional value | Terminal share of value |","|---|---:|---:|---:|---:|---:|"]
    for row in rows:
        s=row["scenario"]
        lines.append("| "+" | ".join(str(x) for x in (s["id"],s["annual_model_roe_pct"],s["annual_payout_pct"],row["discount_rate_pct"],row["conditional_normalized_value_rub_per_share"],row["terminal_share_of_value_pct"]))+" |")
    lines+=["","## Limitations"]+["- "+v for v in out["limitations"]]
    Path("sber_conditional_equity_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    for row in rows: print("SBER_CONDITIONAL_VALUE",json.dumps(row))
    print("SBER_CONDITIONAL_COVERAGE",len(rows),sum(len(r["periods"]) for r in rows),out["current_fair_value"] is not None)
if __name__=="__main__":
    main()
