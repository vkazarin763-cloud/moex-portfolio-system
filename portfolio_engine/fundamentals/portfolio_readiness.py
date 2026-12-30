"""Evidence readiness, not investment ranking or execution."""
import json
from pathlib import Path
from collections import Counter
from portfolio_engine.fundamentals.integrated_issuer_research import load,index,same

def build(cards,portfolio):
    ci=index(cards["rows"])
    pi=index(portfolio["rows"])
    same(ci,pi)
    rows=[]
    for k,c in ci.items():
        p=pi[k]
        gates={
            "issuer_sector": "present" if c.get("sector") else "missing",
            "financial_facts": "present_unverified" if c.get("financial_facts") else "missing",
            "cash_evidence": "present_unverified" if c.get("cash_evidence") else "missing",
            "verified_valuation": "missing",
            "current_market_and_liquidity": "missing",
            "instrument_eligibility": "missing",
            "debt_or_regulatory_capital": "missing",
            "common_scenario_returns": "missing",
            "news_review": "pending" if c["current_context"].get("financial_fields_to_verify") else "not_established",
        }
        # Prioritize research work, not securities or direction.
        if gates["news_review"]=="pending":
            route="review_primary_disclosure"
        elif not c.get("sector"):
            route="identify_sector_and_group_source"
        elif not c.get("financial_facts"):
            route="obtain_group_financial_facts"
        elif not c.get("cash_evidence") and not c.get("annual_cash_research"):
            route="obtain_sector_specific_cash_or_capital_inputs"
        else:
            route="resolve_model_and_market_evidence"
        rows.append({"issuer_key":k,"tickers":c["tickers"],"ticker":c.get("ticker"),
            "gates":gates,"next_research_route":route,"research_actions":c["research_actions"],
            "existing_gaps":p["research_gaps"],"eligible":False,"direction":None,"weight":None})
    return {"research_only":True,"trading_enabled":False,"rows":rows,
        "counts":{"issuers":len(rows),"eligible":0,"routes":dict(Counter(r["next_research_route"] for r in rows))},
        "limitations":["Presence is not verification. No gate may promote a security from conditional or archived evidence.",
          "News review routes are work priorities, not directional signals. No portfolio allocation or orders.",
          "Current pilot deliberately withholds all eligibility until validated evidence adapters exist."]}

def main():
    c,h=load("integrated_issuer_research.json")
    p,ph=load("portfolio_research_engine.json")
    if p["source_sha256"]!=h: raise ValueError("Portfolio lineage mismatch")
    out=build(c,p)
    out["source_sha256"]={"cards":h,"portfolio":ph}
    Path("portfolio_readiness.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("PORTFOLIO_READINESS",json.dumps(out["counts"]),flush=True)



def documents(state,groups,now):
    """Reject duplicate or unverifiable candidates; keep their reason and revision."""
    from collections import defaultdict
    from datetime import datetime
    from decimal import Decimal
    import re
    from .integrated_issuer_research import record_revision
    archive=json.loads(Path("docs/portfolio/data/archive-audit.json").read_bytes())
    docs=defaultdict(list)
    seen=set()
    for key,r in state["progress"].items():
        issuer=r["issuer"]
        if issuer not in groups or r["ticker"] not in groups[issuer]["tickers"]:
            raise ValueError("Document identity mismatch")
        if r.get("eligible") is not False or r.get("approved") is not False:
            raise ValueError("Unexpected promotion")
        record={"key":key,"issues":list(r.get("issues",[]))}
        docs[issuer].append(record)
        if r.get("error"):
            record["issues"].append("collection_error")
            continue
        src=r["source"]
        digest=r["pdf_sha256"]
        record.update(pdf=digest,source=src,months=r["months"],year=r["year"])
        if not all(re.fullmatch("[0-9a-f]{64}",v) for v in (digest,src["sha256"])) or not src["url"].startswith("https://"):
            raise ValueError("Invalid provenance")
        if not r.get("identity_candidate") or not r.get("ifrs_indicator") or "ocr" in r:
            record["issues"].append("scope_review")
        stamp=datetime.fromisoformat(src["retrieved_at"])
        if not stamp.tzinfo or stamp>now or r["months"] not in (3,6,9,12) or (r["year"],r["months"])>=(stamp.year,stamp.month):
            record["issues"].append("time")
        if digest in seen:
            record["issues"].append("duplicate")
        seen.add(digest)
        if record["issues"]:
            continue
        measures={}
        for name,v in r["observations"].items():
            if v.get("currency") not in ("RUB","USD") or v["scale"] not in (0,3,6,9):
                record["issues"].append("unit")
                break
            value=Decimal(str(v["value"])).scaleb(v["scale"])
            if not value.is_finite():
                raise ValueError("nonfinite metric")
            measures[name]=dict(amount=format(value,"f"),currency=v["currency"],page=v.get("page"),
                                method=v.get("method") or v.get("label"))
        if not record["issues"] and measures and len({m["currency"] for m in measures.values()})==1:
            record["normalized"]=measures
            audit=archive.get(key,{})
            record["archive_status"]=audit.get("status") if audit.get("revision")==record_revision(r) else "pending"
            record["perimeter_verified"]=r.get("perimeter_verified") is True
    return docs


def sector_map():
    root=Path(__file__).parent
    sectors={"AFKS":"holding"}
    for kind,sector in (("utility","utility"),("metals","metals"),("oil_gas","oil_gas"),("bank","bank")):
        batch,_=load(str(root/(kind+"_disclosure_batch.json")))
        for row in batch["rows"]:
            sectors[row["ticker"]]=sector
    return sectors


def integrate(card,docs,sector):
    from .sector_model_engine import TEMPLATES, evaluate
    from .shared_cashflow_research import residual_sensitivity
    from decimal import Decimal
    spec=TEMPLATES.get(sector,{})
    approach=spec.get("valuation") or {"utility":"regulated cash flows after investment",
                                      "holding":"SOTP net of parent liabilities"}.get(sector)
    facts=[f["data"] for f in card["financial_facts"] or []]
    diagnostic=card.get("sector_diagnostic")
    if facts and spec and all(f["period_end"]==card["financial_period_end"] for f in card["financial_facts"]):
        calculated=evaluate(sector,facts)
        if calculated["result"] is not None:
            diagnostic=calculated["result"]
    cash=None
    for d in sorted(docs,key=lambda d:d.get("year",0),reverse=True):
        m=d.get("normalized",{})
        if sector in ("metals","gold_mining","oil_gas","utility","chemicals") and d.get("months")==12 and {"cfo","cash_capex"}<=m.keys():
            cash=dict(year=d["year"],pdf=d["pdf"],currency=m["cfo"]["currency"],
                      sensitivity=residual_sensitivity(Decimal(m["cfo"]["amount"]),Decimal(m["cash_capex"]["amount"])))
            break
    from .annual_cash_forecast import linked_forecast
    from .valuation_engine import linked_scenarios
    return dict(method=approach,conditional=linked_scenarios(card),forecast=linked_forecast(card),drivers=spec.get("drivers",[]),sector_diagnostic=diagnostic,
                missing_model_inputs=spec.get("missing_for_valuation",[]),annual_cash_diagnostic=cash)



def preliminary_observation(card, documents, now):
    """Describe business trends, not valuation, investment direction or admission.

    Reuse archived comparisons and replayed recent documents. Missing facts are
    unknown, never zero. No DCF, broker permissions or market quote is required
    to *observe* fundamentals; none of those gates is bypassed for paper orders.
    """
    from calendar import monthrange
    from datetime import date
    from decimal import Decimal, InvalidOperation
    import re

    reviewed = {"reviewed_issuer_release", "primary_disclosure_table_reviewed",
                "reviewed_primary_pdf_text"}
    provisional = {"hash_bound_pdf_layout_text_visual_pending",
                   "hash_bound_pdf_layout_text_review_visual_pending",
                   "issuer_indexed_excerpt_full_page_unavailable"}
    def recent(period):
        try:
            return 0 <= (now.date() - date.fromisoformat(period)).days <= 210
        except (ValueError, TypeError):
            return False

    current_docs = []
    for doc in documents:
        if (doc.get("archive_status") != "reproduced" or doc.get("issues")
                or not doc.get("normalized")):
            continue
        year, month = doc["year"], doc["months"]
        end = date(year, month, monthrange(year, month)[1]).isoformat()
        if recent(end):
            current_docs.append(dict(period_end=end, pdf=doc["pdf"],
                                     metrics=sorted(doc["normalized"]),
                                     perimeter_verified=doc.get("perimeter_verified") is True))

    # A comparison group must have a common dated source and ledger revision.
    # Archived prior columns are candidate comparators, not independently
    # established like-for-like consolidation scopes.
    sources = {}
    for fact in card.get("financial_facts") or []:
        if fact.get("source_status") not in reviewed | provisional:
            continue
        period, url, digest = (fact.get(k) for k in
                               ("period_end", "source_url", "source_ledger_sha256"))
        if (not recent(period) or period != card.get("financial_period_end")
                or not isinstance(url, str) or not url.startswith("https://")
                or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)):
            continue
        m = fact.get("data") or {}
        if m.get("unit") not in ("million RUB", "billion RUB", "million USD",
                                 "billion USD", "percent"):
            continue
        try:
            a, z = (Decimal(str(m[k])) for k in ("value", "prior"))
        except (KeyError, InvalidOperation, ValueError, TypeError):
            continue
        if not a.is_finite() or not z.is_finite():
            continue
        sources.setdefault((period, url, digest), []).append(
            (m.get("metric"), a, z, m["unit"], fact["source_status"]))

    axes = {}
    ambiguity = len(sources) > 1
    provenance = None
    if len(sources) == 1:
        (period, url, digest), values = next(iter(sources.items()))
        provenance = dict(period_end=period, url=url, ledger_sha256=digest)
        by_metric = {}
        for name, a, z, unit, status in values:
            if name in by_metric and by_metric[name] != (a, z, unit, status):
                ambiguity = True
            by_metric[name] = (a, z, unit, status)

        def axis(label, names, sign=1):
            # One indicator per axis, no repeated EBITDA/profit votes.
            for name in names:
                if name not in by_metric:
                    continue
                a, z, unit, status = by_metric[name]
                if z <= 0 or a < 0:
                    continue
                change = (a-z)*sign
                axes[label] = dict(metric=name, current=str(a), prior=str(z), unit=unit,
                                   trend="improving" if change > 0 else
                                         "deteriorating" if change < 0 else "flat",
                                   source_status=status)
                break

        if card.get("sector") == "bank":
            axis("margin", ("net_interest_margin",))
            axis("credit_risk", ("cost_of_risk",), -1)
        elif card.get("sector"):
            axis("sales", ("revenue",))
            axis("operating_performance", ("operating_profit", "adjusted_ebitda_pre_ifrs16",
                                           "adjusted_ebitda", "ebitda", "oibda"))
            axis("operating_cash", ("operating_cash_flow",))
        if ambiguity:
            axes = {}

    signs = {v["trend"] for v in axes.values()} - {"flat"}
    # A single metric can identify a research question, not an overall trend.
    trend = ("mixed" if len(signs) > 1 else next(iter(signs), "flat")) if len(axes) >= 2 else None
    grade = "insufficient"
    if axes:
        grade = ("archived_comparison" if all(x["source_status"] in reviewed for x in axes.values())
                 else "provisional_source")
    elif current_docs:
        grade = "recent_replayed_document"
    limitations = ["not_independent_review", "no_expected_return", "not_a_trade_signal"]
    if current_docs and not all(x["perimeter_verified"] for x in current_docs):
        limitations.append("consolidation_scope_pending")
    if ambiguity:
        limitations.append("ambiguous_comparison")
    if card.get("watch") or card.get("review_fields"):
        limitations.append("issuer_event_review")
    return dict(status=grade, business_trend=trend, indicators=axes,
                comparison_source=provenance, recent_documents=current_docs,
                limitations=limitations, valuation_required_for_observation=False,
                direction=None, weight=None, eligible=False)


def cycle(state,models,now,*,quotes=None,verified=None,news=None,previous=None):
    """Join versioned research with paper gates. Never synthesize a verified row."""
    from datetime import datetime
    from hashlib import sha256
    from .portfolio_research_engine import build as portfolio
    from .operating_factor_diagnostics import translation
    from ..paper.market import checkpoint
    from ..paper.strategy import research_check
    from ..cashflows.feed import reviewed_rows,packets
    if models.get("research_only") is not True or models.get("trading_enabled") is not False:
        raise ValueError("scope")
    from ..paper.listing import active
    identity=checkpoint()["identity"]
    current_instruments=active(identity["instruments"],now)
    cards=index(models["rows"])
    same(cards,index(identity["issuer_groups"]))
    if datetime.fromisoformat(models["observed_at"])>now:
        raise ValueError("Future archive")
    rows=reviewed_rows(verified or {},now)
    docs=documents(state,cards,now)
    sectors=sector_map()
    age=(now-datetime.fromisoformat(models["market_observed_at"])).total_seconds()
    context=(0<=age<=86400 and models["listing_reconciled"] and models["statuses"].get("listing")=="complete"
             and models["statuses"].get("macro")=="complete" and bool(models["macro"])
             and all(m["effective_date"]<=now.date().isoformat() and m.get("source_sha256") for m in models["macro"]))
    rates=[m for m in models["macro"] if m["metric"]=="USD_RUB_official" and m["unit"]=="RUB per USD"]
    usable={d["key"] for items in docs.values() for d in items if d.get("normalized")}
    valid={k:r for k,r in state["progress"].items() if k in usable}
    ttm=list(packets(valid))
    from ..cashflows.rolling import rolling
    for archived in json.loads(Path("docs/portfolio/data/interim-2026.json").read_text()):
        try:
            rebuilt=rolling(*archived["inputs"],now)
        except ValueError:
            continue
        if archived["ticker"] not in cards[rebuilt["issuer_key"]]["tickers"] or rebuilt["values"]!=archived["values"]:
            raise ValueError("TTM revision")
        ttm.append(rebuilt)
    from .annual_cash_forecast import projection_inputs, annual_bridge, economic_bridge, annual_cash_coverage
    assembled=[]
    reports={}
    old=(previous or {}).get("issuers",{})
    root=Path(__file__).parent
    primary=json.loads((root/"priority_evidence.json").read_bytes())
    primary["SBER"]=json.loads((root/"sber_interest_income_evidence_2026_12_20.json").read_bytes())
    dependencies=sorted(root.glob("*.py"))+[root/"ydex_valuation_reference_2026_12_20.json",
                                           root.parent/"data/public_research_checkpoint_2026_12_20.json"]
    engine=sha256(b"".join(sha256(f.read_bytes()).digest() for f in dependencies)).hexdigest()
    reused=0
    for k,c in cards.items():
        tickers=c["tickers"]
        sector=c["sector"] or next((sectors[t] for t in tickers if t in sectors),None)
        evidence=docs.get(k,[])
        inputs=projection_inputs(c["ticker"])
        facts=primary.get(c["ticker"])
        digest=sha256(json.dumps([engine,sector,c,evidence,inputs,facts],sort_keys=True).encode()).hexdigest()
        if old.get(k,{}).get("revision")==digest:
            analysis=old[k]["analysis"]
            reused+=1
        else:
            analysis=integrate(c,evidence,sector)
            coverage=annual_cash_coverage(evidence)
            if coverage:
                analysis["cash_coverage"]=coverage
            if inputs:
                analysis["projection"]=annual_bridge(c,evidence,analysis["forecast"],inputs)
                if facts:
                    analysis["economics"]=economic_bridge(c["ticker"],analysis["projection"],facts)
        forecast=analysis["forecast"]
        research=dict(c,sector=sector,annual_cash_research=forecast,
                      valuation=dict(c["valuation"],scenarios=analysis["conditional"]),
                      cash_evidence="cash_evidence" in c["overlays"],
                      current_context=dict(news_status="unverified",financial_fields_to_verify=c["review_fields"]))
        assembled.append(research)
        fx=None
        if context and len(rates)==1 and (c["factors"] or {}).get("usd_residual_million") is not None:
            rate=rates[0]
            fx=dict(effective_date=rate["effective_date"],reference=rate["value"],
                    source_sha256=rate["source_sha256"],economic_effect=None,
                    fixed_flow_translation=translation(c["factors"]["usd_residual_million"],rate["value"]))
        instruments={}
        for t in tickers:
            result=research_check(t,k,quotes or {},rows,news or {},now)
            if not all(rows.get(t,{}).get(flag) is True for flag in ("perimeter_verified","cashflow_verified")):
                result["blocked"].append("financial_validation")
            if (news or {}).get("independently_reviewed") is not True:
                result["blocked"].append("events_not_verified")
            if t not in current_instruments:
                result["blocked"].append("outside_current_listing")
            if not context:
                result["blocked"].append("macro_or_listing_stale")
            if c["watch"] or c["review_fields"] or set(tickers).intersection((news or {}).get("watch",[])):
                result["blocked"].append("issuer_event_review")
            if not sector or (t in rows and sector!=rows[t].get("sector")):
                result["blocked"].append("sector_review")
            if result["blocked"]:
                result["expected_return"]=None
            instruments[t]=result
        reports[k]=dict(tickers=tickers,sector=sector,revision=digest,analysis=analysis,documents=evidence,
                        source_period=c["financial_period_end"],valuation_date=c["valuation"]["as_of"],
                        preliminary=preliminary_observation(dict(c,sector=sector),evidence,now),
                        archived_facts=c["financial_facts"],review_fields=c["review_fields"],
                        watch=c["watch"],overlays=c["overlays"],
                        ttm=[p for p in ttm if p["issuer_key"]==k],instruments=instruments,
                        cases=c["conditional_cases"],
                        discount=c["sensitivity"],operating=c["factors"],macro_translation=fx,hypothesis=c["ai_hypothesis_present"])
    # Timestamp of this join only. Archived assumptions retain their own origin.
    merged=dict(rows=assembled,observed_at=now.isoformat(),market_context_usable=context)
    p=portfolio(merged,sha256(json.dumps(merged,sort_keys=True).encode()).hexdigest(),now)
    routes=build(merged,p)
    for r in routes["rows"]:
        item=reports[r["issuer_key"]]
        route=r["next_research_route"]
        if item["watch"] or item["review_fields"]:
            route="review_primary_disclosure"
        elif any(v.get("normalized") for v in item["documents"]):
            route="verify_consolidation_and_reconcile_revision"
        item["next_review"]=route
        item["archive_gates"]=r["gates"]
    for r in p["rows"]:
        item=reports[r["issuer_key"]]
        returns={t:v["expected_return"] for t,v in item["instruments"].items() if v["expected_return"] is not None}
        r["expected_total_return"]=returns or None
        item["research"]=r
    checks=[v for r in reports.values() for v in r["instruments"].values()]
    counts=dict(issuers=len(cards),shares=len(identity["instruments"]),mapped=len(checks),
                current_universe_size=len(current_instruments),
                current_mapped=sum(t in current_instruments for c in cards.values() for t in c["tickers"]),
                documents=len(state["progress"]),quarterly=sum(bool(r.get("quarters")) for r in state["index"]),
                normalized_issuers=sum(any(d.get("normalized") for d in ds) for ds in docs.values()),
                replayed_documents=sum(d.get("archive_status")=="reproduced" for ds in docs.values() for d in ds),
                verified_scope_issuers=sum(any(d.get("perimeter_verified") and d.get("archive_status")=="reproduced"
                                                for d in ds) for ds in docs.values()),
                normalized_documents=sum(bool(d.get("normalized")) for ds in docs.values() for d in ds),
                ttm=len(ttm),sector_routes=sum(bool(r["sector"]) for r in reports.values()),
                cash_diagnostics=sum(bool(r["analysis"]["annual_cash_diagnostic"]) for r in reports.values()),
                economic_bridges=sum(bool(r["analysis"].get("economics",{}).get("cases")) for r in reports.values()),
                two_year_cash_coverage=sum(bool(r["analysis"].get("cash_coverage")) for r in reports.values()),
                projected_issuers=sum(bool(r["analysis"].get("projection",{}).get("cases")) for r in reports.values()),
                annual_forecasts=sum(bool((r["analysis"]["forecast"] or {}).get("scenarios")) for r in reports.values()),
                conditional=sum(any(v.get("shocks") for v in r["discount"]) for r in reports.values()),
                reviewed_returns=sum(r["expected_return"] is not None for r in checks),cached=reused)
    counts.update(observation_issuers=sum(r["preliminary"]["status"]!="insufficient" for r in reports.values()),
                  observation_trends=sum(r["preliminary"]["business_trend"] is not None for r in reports.values()),
                  observation_archived_comparisons=sum(r["preliminary"]["status"]=="archived_comparison" for r in reports.values()),
                  macro_translations=sum(r["macro_translation"] is not None for r in reports.values()),
                  verified_valuations=sum(bool(rows.get(t,{}).get("approved") is True and
                    rows[t].get("valuation_verified") is True) for c in cards.values() for t in c["tickers"]),
                  overlay_issuers=sum(bool(set(c["overlays"])-{"cash_evidence"}) for c in cards.values()),
                  scenarios=sum(bool(x.get("shocks")) for c in cards.values() for x in c["sensitivity"]),
                  repricings=sum(len(x.get("shocks") or []) for c in cards.values() for x in c["sensitivity"]),
                  operating_cases=sum(len((c.get("factors") or {}).get("scenarios",[])) for c in cards.values()),
                  complete_forecasts=sum(any(x["expected_return"] is not None for x in r["instruments"].values())
                                         and bool((r["analysis"]["forecast"] or {}).get("scenarios"))
                                         for r in reports.values()))
    return dict(research_only=True,trading_enabled=False,as_of=now.isoformat(),counts=counts,
                excluded_tickers=sorted(i["secid"] for i in identity["instruments"] if i["secid"] not in current_instruments),
                unmapped=sorted({i["secid"] for i in identity["instruments"]}-{t for c in cards.values() for t in c["tickers"]}),
                model_as_of=models["observed_at"],market_as_of=models["market_observed_at"],
                macro=models["macro"] if context else None,source_sha256=models["source_sha256"],
                preliminary_observation=dict(research_only=True,orders_enabled=False,
                    review_list=sorted(k for k,r in reports.items() if r["preliminary"]["status"]!="insufficient"),
                    method="dated archived business indicators and recent replayed document coverage; no allocation"),
                blocks=dict(Counter(k for v in checks for k in v["blocked"])),issuers=reports)


def attach_observation_context(result, market, news, now):
    """Read-only context; never modifies admission, direction or allocation."""
    from ..paper.market import fresh, eligible
    market_ok = fresh(market.get("observed"), now, 120) and not market.get("errors")
    news_ok = news.get("complete") is True and fresh(news.get("at"), now, 21600)
    count = 0
    for key in result["preliminary_observation"]["review_list"]:
        row = result["issuers"][key]
        quotes = {}
        for ticker in row["tickers"]:
            q = market.get("quotes", {}).get(ticker)
            if q and market_ok and eligible(q, now):
                quotes[ticker] = {k:q[k] for k in ("bid","ask","at","turnover","lot","isin")}
        count += bool(quotes)
        row["preliminary"]["context"] = dict(quotes=quotes,
            market_status="fresh_liquid" if quotes else "unavailable_or_stale",
            news_status=("event_watch" if set(row["tickers"]) & set(news.get("watch",[]))
                         else "no_watch_in_snapshot") if news_ok else "unavailable_or_stale",
            news_at=news.get("at"), market_at=market.get("observed"),
            independent_news_review=False)
    result["counts"]["observation_live_quotes"] = count
    result["counts"]["observation_fresh_news"] = len(result["preliminary_observation"]["review_list"]) if news_ok else 0
    return result


def run_cycle(state_path,output,now,market_path=None):
    """Public research pass. No broker, write slots, API tokens or model calls."""
    from hashlib import sha256
    from datetime import datetime
    from ..cashflows.reprocess import write
    root=Path("docs/portfolio/data")
    models,digest=load(str(root/"public-models.json"))
    if digest!="e96a7d8fd78ae10c1688cef92240c461a6bcde51e7be1fc3240f3ee786e21387":
        raise ValueError("Unreviewed model snapshot")
    baseline=Path("portfolio_engine/data/research_baseline_2026_12_19.json")
    if sha256(baseline.read_bytes()).hexdigest()!=models["baseline"]:
        raise ValueError("Baseline changed")
    if market_path:
        market,mh=load(str(market_path))
        if (market["source_sha256"]["baseline"]!=models["baseline"] or
                market["source_sha256"]["versioned_checkpoint"]!=sha256(Path("portfolio_engine/data/public_research_checkpoint_2026_12_20.json").read_bytes()).hexdigest()):
            raise ValueError("Different market universe")
        current=index(market["rows"])
        same(index(models["rows"]),current)
        for c in models["rows"]:
            m=current[c["issuer_key"]]
            c.update(watch=bool(m["news_reporting_watch"]),review_fields=m["financial_fields_to_verify"])
        from ..paper.listing import reconcile
        from ..paper.market import checkpoint
        sources=market["sources"]
        listing_ok=reconcile(checkpoint()["identity"]["instruments"],sources["listing"],
                             datetime.fromisoformat(market["observed_at"]),now)
        models.update(market_observed_at=market["observed_at"],macro=sources["macro"].get("rows",[]),
                      statuses={k:v["status"] for k,v in sources.items()},
                      listing_reconciled=listing_ok)
        models["source_sha256"]["current_market_cycle"]=mh
    raw=Path(state_path).read_bytes()
    previous=None
    if output.exists():
        try:
            previous=load(str(output))[0]
            if not isinstance(previous.get("issuers"),dict):
                previous=None
        except (ValueError,TypeError,KeyError,AttributeError):
            previous=None
    result=cycle(json.loads(raw),models,now,previous=previous)
    result["state_sha256"]=sha256(raw).hexdigest()
    result["models_sha256"]=digest
    write(output,result)
    print("READINESS",json.dumps(result["counts"]),result["blocks"])


if __name__=="__main__":
    import sys
    from datetime import datetime,timezone
    if len(sys.argv)==1:
        main()
    else:
        import argparse
        parser=argparse.ArgumentParser()
        parser.add_argument("--state",required=True,type=Path)
        parser.add_argument("--market",type=Path)
        parser.add_argument("--output",required=True,type=Path)
        a=parser.parse_args()
        run_cycle(a.state,a.output,datetime.now(timezone.utc),a.market)
