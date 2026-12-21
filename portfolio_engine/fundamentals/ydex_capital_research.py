"""Reconcile dated Yandex capital disclosures and comparable earnings; no investment actions."""
import json
from pathlib import Path
from decimal import Decimal as D
from datetime import datetime,date,timezone
from hashlib import sha256

def load(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only source required")
    return d

def n(v):
    x=D(str(v))
    if not x.is_finite() or x<=0: raise ValueError("Positive finite input required")
    return x

def rounded(x):
    return str(x.quantize(D(".001")))

def main():
    raw=Path("issuer_information_refresh.json").read_bytes()
    refresh=load("issuer_information_refresh.json")
    ledger_path=Path(__file__).with_name("ydex_capital_and_earnings_evidence_2026_12_20.json")
    ledger=load(ledger_path)
    if ledger["ticker"]!="YDEX": raise ValueError("Issuer mismatch")
    now=datetime.now(timezone.utc)
    observed=datetime.fromisoformat(refresh["observed_at"])
    if date.fromisoformat(ledger["retrieved_date"])>now.date(): raise ValueError("Future source")
    c,i,a,g=(ledger[k] for k in ("capital","interim","annual","guidance"))
    if any(not x["url"].startswith("https://ir.yandex.ru/") for x in (c,i,a,g)):
        raise ValueError("Unexpected source")
    if (i["period_end"]!="2026-09-30" or a["period_end"]!="2025-12-31"
        or i["unit"]!="billion RUB" or a["unit"]!=i["unit"]
        or date.fromisoformat(c["as_of"])>observed.date()
        or date.fromisoformat(g["publication_date"])>observed.date()):
        raise ValueError("Scope mismatch")
    ordinary=n(c["all_issued"])-n(c["preferred"])
    voting=n(c["voting_ordinary"])
    incentive=n(c["incentive_administrator_ordinary_no_vote_no_dividend"])
    if ordinary!=voting+incentive: raise ValueError("Capital subtotal mismatch")
    ps=[p for p in refresh["profiles"] if p["ticker"]=="YDEX"]
    if len(ps)!=1 or len(ps[0]["market_refresh"])!=1: raise ValueError("Market coverage")
    p=ps[0]; row=p["market_refresh"][0]; e=row["market_evidence"]; q=e["quote"]; s=e["share_class"]
    if (row["status"] not in ("older_last_trade","recent_at_collection") or e["errors"]
        or s["finam_isin_confirmed"] is not True or s["SECID"]!="YDEX" or s["ISIN"]!="RU000A107T19"
        or s["CURRENCYID"]!="SUR" or q["kind"]!="last_trade_not_close" or q["is_data_snapshot"] is not False
        or not 0<=(observed-datetime.fromisoformat(q["timestamp"])).total_seconds()<=96*3600):
        raise ValueError("Invalid dated market reference")
    price=n(q["last"]); moex=n(s["ISSUESIZE"])
    ttm={k:n(a[k])-n(i["prior_"+k])+n(i[k]) for k in ("revenue","net_income","adjusted_net_income","adjusted_ebitda")}
    if ttm["net_income"]!=n(i["net_income"])+n(a["q4_net_income"]): raise ValueError("TTM bridge mismatch")
    saved=p["baseline_financial_and_verified_event_evidence"]["financial_evidence"]["integrated_dossier"]["ttm"]["metrics"]
    for k,v in ttm.items():
        matches=[m for m in saved if m["metric"]==k and m["unit"]=="billion RUB"]
        if len(matches)!=1 or n(matches[0]["ttm"])!=v: raise ValueError("TTM discrepancy: "+k)
    rows=[]
    for name,count in (("issuer_voting_ordinary_dated",voting),("moex_issued_class",moex),("issuer_all_ordinary_dated",ordinary)):
        value=price*count/D(1000000000)
        rows.append({"basis":name,"share_count":str(count),"reference_share_value_billion_rub":rounded(value),
                    "value_over_ttm_group_net_income":rounded(value/ttm["net_income"]),
                    "value_over_ttm_adjusted_net_income":rounded(value/ttm["adjusted_net_income"]),
                    "status":"descriptive_reference_not_verified_capitalization_or_pe"})
    out={"research_only":True,"trading_enabled":False,"ticker":"YDEX","observed_at":refresh["observed_at"],
         "analysis_created_at":now.isoformat(),"source_sha256":sha256(raw).hexdigest(),
         "ledger_sha256":sha256(ledger_path.read_bytes()).hexdigest(),"evidence":ledger,
         "last_trade_rub":str(price),"last_trade_timestamp":q["timestamp"],
         "issuer_ordinary_minus_moex_count":str(ordinary-moex),
         "incentive_shares_pct_of_ordinary":rounded(incentive/ordinary*100),
         "ttm_period_end":i["period_end"],"ttm_billion_rub":{k:str(v) for k,v in ttm.items()},
         "capital_reference_rows":rows,"management_guidance":g,
         "limitations":ledger["limitations"]+["Dated share counts are not interchangeable with weighted average EPS shares.",
            "No forecast, verified market cap, target price, ranking, allocations or orders."]}
    Path("ydex_capital_research.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("YDEX_CAPITAL_RECONCILIATION",json.dumps({k:out[k] for k in ("last_trade_rub","last_trade_timestamp","issuer_ordinary_minus_moex_count","incentive_shares_pct_of_ordinary","ttm_billion_rub","capital_reference_rows")}))
    print("YDEX_CAPITAL_COVERAGE",len(rows),len(ttm))
if __name__=="__main__":
    main()
