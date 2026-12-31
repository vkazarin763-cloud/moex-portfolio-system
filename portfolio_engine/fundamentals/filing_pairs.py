"""Research comparisons only. Preserve the source signs, dates and PDF references."""
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
import re
from urllib.parse import urlparse

from .integrated_issuer_research import record_revision

METRICS = {
    "revenue": "revenue", "profit": "profit_for_period", "cfo": "operating_cash_flow",
    "combined": "signed_purchases_of_ppe_and_intangibles", "ppe": "signed_purchases_of_ppe",
}
PAIRS = (("revenue","cfo"), ("revenue","profit"), ("profit","cfo"),
         ("cfo","combined"), ("cfo","ppe"))
LIMIT = "Diagnostic replay only; consolidation scope not independently verified. No price or trade conclusion."
EXTRA = "Preserve signs. Purchases are investing outflows, not operating costs. PPE alone is not total CAPEX. Do not infer free cash flow, debt or valuation from these facts."


def fact(v, name, end, row):
    if not isinstance(v, dict) or not {"value","prior","page","currency","scale"} <= v.keys():
        return None
    scale = v["scale"]
    if (type(v["page"]) is not int or v["page"] <= 0 or type(scale) is not int or scale not in (3,6,9)
            or v["currency"] not in ("RUB","USD") or not v.get("label")):
        return None
    values = [v[k] for k in ("value","prior")]
    if any(type(x) not in (int,float) for x in values):
        return None
    current, prior = (Decimal(str(x)) * Decimal(10)**(scale-6) for x in values)
    if not current.is_finite() or not prior.is_finite():
        return None
    if name == "revenue" and min(current,prior) <= 0:
        return None
    if name in ("ppe","combined") and max(current,prior) > 0:
        return None
    return dict(metric=METRICS[name],current=str(current),prior=str(prior),
                unit="million "+v["currency"],period_end=end.isoformat(),page=v["page"],
                source_url=row["source"]["url"],pdf_sha256=row["pdf_sha256"])


def extract(item,row,h,now):
    if (item.get("status") != "exact_extraction_match" or item.get("issues") != []
            or item.get("mismatched") != [] or item.get("revision") != record_revision(row)
            or row.get("issues") != [] or "ocr" in row or row.get("error")
            or any(r.get(f) is not False for r in (item,row) for f in ("eligible","approved"))
            or row.get("ifrs_indicator") is not True or not row.get("identity_candidate")
            or item.get("ticker") != row["ticker"] or h["tickers"][:1] != [row["ticker"]]
            or h["issuer_key"] != row["issuer"] or row["months"] not in (3,6,9,12)):
        return None
    src = row["source"]
    if urlparse(src["url"]).scheme != "https" or not urlparse(src["url"]).hostname:
        return None
    for field,digest in (("source_sha256",src["sha256"]),("pdf_sha256",row["pdf_sha256"])):
        if not re.fullmatch("[0-9a-f]{64}",digest) or item[field] != digest:
            return None
    end = date(row["year"],row["months"],monthrange(row["year"],row["months"])[1])
    retrieved = datetime.fromisoformat(src["retrieved_at"])
    if not (end < retrieved.date() and retrieved <= now and 0 <= (now.date()-end).days <= 210):
        return None
    obs = row["observations"]
    if sorted(obs) != sorted(item["matched"]):
        return None
    values = {k:fact(obs.get(k),k,end,row) for k in METRICS}
    for left,right in PAIRS:
        a,b = values[left],values[right]
        if not a or not b or a["unit"] != b["unit"] or obs[left]["scale"] != obs[right]["scale"]:
            continue
        facts = [dict(id=label,type="financial",status="diagnostic_pdf_replay_scope_pending",data=value)
                 for label,value in zip("AB",(a,b))]
        limitations = [LIMIT]
        if (left,right) != PAIRS[0] or min(Decimal(b["current"]),Decimal(b["prior"])) <= 0:
            limitations.append(EXTRA)
        packet = dict(ticker=row["ticker"],facts=facts,limitations=limitations)
        source = dict(period_end=end.isoformat(),url=src["url"],ledger_sha256=item["revision"],diagnostic_only=True)
        return dict(issuer_key=row["issuer"],source=source,packet=packet,packet_sha256=record_revision(packet))
    return None


def collect(state, replay, hypotheses, now):
    if replay.get("research_only") is not True or replay.get("trading_enabled") is not False:
        raise ValueError("research_only")
    groups = defaultdict(list)
    for item in replay["rows"]:
        row = state["progress"].get(item["key"])
        if not row or row.get("issuer") not in hypotheses:
            continue
        try:
            pair = extract(item,row,hypotheses[row["issuer"]],now)
        except (ValueError,TypeError,KeyError,ArithmeticError,OverflowError):
            continue
        if pair:
            groups[row["issuer"]].append(pair)
    result = {}
    for issuer, items in groups.items():
        last = max(x["source"]["period_end"] for x in items)
        latest = [x for x in items if x["source"]["period_end"] == last]
        if len(latest) == 1:
            result[issuer] = latest[0]
    return result


def describe(pair):
    facts = pair["packet"]["facts"]
    changes = []
    for f in facts:
        d = f["data"]
        a,z = Decimal(d["current"]),Decimal(d["prior"])
        changes.append(dict(metric=d["metric"],current=str(a),prior=str(z),change=str(a-z),
                            unit=d["unit"],page=d["page"],period_end=d["period_end"]))
    first,second = changes
    flags = ["consolidation_scope_pending","not_independent_review"]
    if first["metric"] == "revenue" and Decimal(first["change"]) > 0 and Decimal(second["change"]) < 0:
        flags.append("revenue_up_second_indicator_down")
    if second["metric"].startswith("signed_purchases"):
        flags.append("investment_outflow_not_total_capex")
    if any(x["metric"] == "operating_cash_flow" and Decimal(x["current"]) < 0 for x in changes):
        flags.append("negative_operating_cash_flow")
    return dict(changes=changes,flags=flags,source=pair["source"],pdf_sha256=facts[0]["data"]["pdf_sha256"])


def next_source_check(documents, today):
    """Report a specific reason to acquire or review more evidence, without promoting a row."""
    recent=[]
    for doc in documents:
        year,months=doc.get("year"),doc.get("months")
        if type(year) is int and months in (3,6,9,12):
            end=date(year,months,monthrange(year,months)[1])
            if 0 <= (today-end).days <= 210:
                recent.append(doc)
    if not recent:
        return "obtain_recent_filing"
    if any(d.get("normalized") and not d.get("issues") for d in recent):
        return "verify_comparable_columns_and_replay"
    problems={str(i).lower() for d in recent for i in d.get("issues",[])}
    if any("ocr" in issue for issue in problems):
        return "review_scanned_statement"
    if problems.intersection({"identity","standard","scope_review"}):
        return "verify_issuer_and_reporting_basis"
    return "review_unmatched_statement_rows"


def coverage(queue, pairs, research, *, issuers=None, today=None, page_cutoff=None):
    from ..paper.experimental import financial_counterpoints,require_paper
    for obj in (queue,research):
        require_paper(obj)
    if page_cutoff is not None:
        from .filing_pages import ledger, review
        pages = ledger()
    sources={x["issuer_key"]:x for x in research["rows"]}
    rows=[]
    for r in queue["rows"]:
        issuer,t=r["issuer_key"],r["ticker"]
        record=sources[issuer]
        m=record["preliminary_metrics"]
        if m["ticker"] != t or r["execution_allowed"] is not False:
            raise ValueError("cross_issuer")
        pair=pairs.get(issuer)
        if pair and (pair["packet"]["ticker"] != t or pair["issuer_key"] != issuer):
            raise ValueError("cross_packet")
        author=record.get("analyst") or record.get("diagnostic_analyst")
        if record.get("analyst"):
            stage="primary_analysis"
        elif record.get("diagnostic_analyst"):
            stage="diagnostic_analysis"
        elif pair:
            stage="awaiting_diagnostic_analysis"
        else:
            stage="missing_comparable_filing"
        next_check = None
        if stage == "missing_comparable_filing" and issuers is not None:
            next_check = next_source_check(issuers[issuer]["documents"],today)
        rows.append(dict(ticker=t,issuer_key=issuer,stage=stage,next_check=next_check,
                         filing=describe(pair) if pair else None,
                         analyst_provider=author.get("provider") if author else None,
                         metric_gaps=m["reasons"],sector=m.get("sector"),
                         metric_checks=financial_counterpoints(m.get("metrics") or {},None),
                         execution_allowed=False,gate_pass=False))
        if page_cutoff is not None:
            rows[-1]["historical_review"] = review(pair,t,pages,page_cutoff)
    return dict(research_only=True,trading_enabled=False,rows=rows,
                gaps=dict(Counter(r["next_check"] for r in rows if r["next_check"])),
                counts=dict(Counter(r["stage"] for r in rows)),source_pairs=sum(bool(r["filing"]) for r in rows))


def trial_match(research):
    """Reuse the single authorized response only with the original Groq record."""
    import json
    from pathlib import Path
    from ..paper.experimental import require_paper
    require_paper(research)
    trial = json.loads((Path(__file__).parents[1]/"data/portfolio_gigachat_trial_2026_12_31.json").read_text())
    require_paper(trial)
    if (trial["gate_pass"] is not False or trial["execution_allowed"] is not False
            or trial["provider"] != "gigachat" or trial["primary_provider"] != "groq"):
        raise ValueError("invalid_trial")
    for row in research["rows"]:
        a = row.get("analyst")
        if (a and a.get("provider") == "groq" and a.get("issuer_key") == row["issuer_key"]
                and a["review"]["ticker"] == trial["issuer"] and trial["issuer"] in row["tickers"]
                and record_revision(a) == trial["source_author_sha256"]):
            return trial
    return None


def prioritize(candidates, priority, previous):
    """Serve untouched packets first within a tier, then least recently attempted."""
    def key(entry):
        h,p,digest=entry
        return (h["issuer_key"] not in priority, bool(h["comparison_source"].get("diagnostic_only")),
                previous.get(digest,""), h["issuer_key"])
    candidates.sort(key=key)
