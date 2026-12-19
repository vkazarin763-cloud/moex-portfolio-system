"""Assemble the current evidence snapshot. No broker actions or investment scores."""
from collections import defaultdict
from datetime import datetime, date
from decimal import Decimal
from pathlib import Path
import json

D = Decimal
BASE = {"MTSS","NVTK","PHOR","PLZL","YDEX"}
EXTRA = {"SBER","X5","GMKN"}
EXPECTED = BASE | EXTRA

def read(path):
    d=json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("research_only") is not True or d.get("trading_enabled") is not False:
        raise ValueError("Research-only evidence required")
    return d

def index(rows,key,expected):
    out={r[key]:r for r in rows}
    if set(out)!=expected or len(out)!=len(rows):
        raise ValueError("Unexpected coverage or duplicate: "+key)
    return out

def num(x):
    d=D(str(x))
    if not d.is_finite(): raise ValueError("Nonfinite input")
    return d

def build(base,market,sensitivity,extra,valuation,context):
    as_of=date.fromisoformat(context["as_of"])
    if any(d["as_of"]!=str(as_of) for d in (base,sensitivity,extra,valuation)):
        raise ValueError("Evidence date mismatch")
    old=index(base["profiles"],"ticker",BASE)
    new=index(extra["issuers"],"ticker",EXTRA)
    val=index(valuation["issuers"],"ticker",EXTRA)
    sens=index(sensitivity["rows"],"ticker",BASE)
    classes=index(market["rows"],"ticker",EXPECTED|{"SBERP"})
    grouped=defaultdict(list)
    for t,r in classes.items():
        issuer="SBER" if t=="SBERP" else t
        q,a,c=r["quote"],r["asset"],r["share_class"]
        if r["errors"] or r["issuer"]!=issuer or not c["finam_isin_confirmed"] or a["isin"]!=c["ISIN"]:
            raise ValueError("Unconfirmed market identity: "+t)
        if c["SECID"]!=t or a["ticker"]!=t or a["quote_currency"]!="RUB" or c["CURRENCYID"] not in ("SUR","RUB"):
            raise ValueError("Invalid market class: "+t)
        observed=datetime.fromisoformat(q["observed_at"])
        stamp=datetime.fromisoformat(q["timestamp"])
        age=(observed-stamp).total_seconds()
        if observed.date()!=as_of or not 0<=age<=300:
            raise ValueError("Invalid quote at collection: "+t)
        price,shares=num(q["last"]),num(c["ISSUESIZE"])
        if price<=0 or shares<=0 or shares%1: raise ValueError("Invalid share value")
        grouped[issuer].append({"ticker":t,"isin":a["isin"],"quote":q,"issued_shares":str(shares),
                               "issued_class_value_rub":str(price*shares),"lot_size":c["LOTSIZE"]})
    profiles=[]
    for t in sorted(EXPECTED):
        share_classes=sorted(grouped[t],key=lambda r:r["ticker"])
        total=sum(num(r["issued_class_value_rub"]) for r in share_classes)
        if t in BASE:
            p=old[t]
            metrics=p["ttm"]["metrics"]
            selected=[{"metric":m["metric"],"unit":m["unit"],"value":m["ttm"],"verification":m["verification"]}
                      for m in metrics if m["metric"] in ("revenue","profit_for_period","profit_attributable_to_shareholders",
                          "normalized_attributable_profit_ex_fx","net_income","adjusted_net_income")]
            report_period=p["annual_interim"]["interim"]["period_end"]
            financial={"integrated_dossier":p,"sensitivity":sens[t]}
            status="integrated_pilot_with_unresolved_items"
            events=list(p["corporate_events"])
            # Retain earlier market snapshot and ratios inside original evidence, not as refreshed estimates.
            limitations=["Original dossier TTM ratios refer to the earlier market snapshot; use the separate refreshed proxies below."]
        else:
            p=new[t]
            v=val[t]
            if {r["ticker"]:int(r["issued_shares"]) for r in share_classes} != {r["ticker"]:r["issued"] for r in v["classes"]}:
                raise ValueError("Expansion capital mismatch")
            z=v["ttm"]
            selected=[] if z is None else [{"metric":m["metric"],"unit":z["unit"],"value":m["value"],
                "verification":"manual_source_review"} for m in z.get("metrics",[z])]
            report_period=p["period_end"]
            financial={"interim":p,"valuation_evidence":v}
            status="expanded_preliminary_dossier"
            events=[]
            limitations=p["limitations"]+v["limitations"]
        proxies=[]
        for m in selected:
            n=num(m["value"])
            ratio=total/D("1000000000")/n if m["unit"]=="billion RUB" and n>0 else None
            proxies.append({**m,"issued_value_over_metric":str(ratio.quantize(D("0.01"))) if ratio is not None else None,
                            "status":"unvalidated_issued_value_proxy" if ratio is not None else "not_calculated"})
        events.extend(e for e in context["events"] if e["ticker"]==t)
        hypotheses=[{"driver":h["driver"],"mechanism":h["mechanism"]} for h in context["transmission_hypotheses"] if t in h["tickers"]]
        profiles.append({"ticker":t,"report_period_end":report_period,"coverage":status,"financial_evidence":financial,
                         "market":{"source_run":50504990286,"share_classes":share_classes,
                            "issued_value_billion_rub":str((total/D("1000000000")).quantize(D("0.01"))),
                            "company_market_cap":None,"ttm_proxies":proxies},
                         "corporate_events":events,"macro_hypotheses":hypotheses,
                         "limitations":limitations+["Outstanding shares and company valuation not verified.","No causal effect of news or macro data established."]})
    return {"research_only":True,"trading_enabled":False,"as_of":str(as_of),"profiles":profiles,
            "macro":context["macro"],"macro_limitations":context["limitations"],
            "source_runs":[50502890422,50504990286,50503485361],
            "limitations":["Saved as-of snapshot, not an automatically refreshed live report.",
              "Five integrated pilot dossiers and three preliminary expansion dossiers are not equivalent in coverage.",
              "Different accounting bases, periods and currencies; no investment ranking or allocation. No backtest."]}

def main():
    root=Path(__file__).parent
    report=build(read("base/issuer_comprehensive_research.json"),read("market/issuer_market_snapshot.json"),
                 read("sensitivity/issuer_sensitivity.json"),read(root/"expansion_batch_2026_12_19.json"),
                 read(root/"expansion_valuation_2026_12_19.json"),read(root/"macro_corporate_context_2026_12_19.json"))
    Path("issuer_current_research.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Current issuer research — "+report["as_of"],
           "Saved snapshot. Issued value is not verified capitalization. No trading or investment ranking.",
           "| Issuer | Period end | Coverage | Issued value, RUB bn | Events |",
           "|---|---|---|---:|---:|"]
    for p in report["profiles"]:
        line=[p["ticker"],p["report_period_end"],p["coverage"],p["market"]["issued_value_billion_rub"],str(len(p["corporate_events"]))]
        lines.append("| "+" | ".join(line)+" |")
        print("CURRENT_PROFILE",*line)
    lines += ["","## TTM proxies","| Issuer | Metric | TTM | Unit | Issued value / metric |","|---|---|---:|---|---:|"]
    for p in report["profiles"]:
        for r in p["market"]["ttm_proxies"]:
            lines.append("| "+" | ".join([p["ticker"],r["metric"],str(r["value"]),r["unit"],r["issued_value_over_metric"] or "N/A"])+" |")
    lines += ["","## Macro snapshot","| Metric | Value | Unit |","|---|---:|---|"]
    for m in report["macro"]: lines.append("| "+" | ".join([m["metric"],str(m["value"]),m["unit"]])+" |")
    lines += ["","## Limitations"]+["- "+s for s in report["limitations"]+report["macro_limitations"]]
    Path("issuer_current_research.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("CURRENT_COVERAGE",len(report["profiles"]),sum(len(p["market"]["share_classes"]) for p in report["profiles"]),sum(len(p["corporate_events"]) for p in report["profiles"]))

if __name__=="__main__":
    main()
