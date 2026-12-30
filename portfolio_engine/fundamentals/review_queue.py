"""Non-promoting audit of existing evidence. No model or broker requests."""
from collections import Counter
import hashlib
import json
from pathlib import Path


def packet_id(source, ticker):
    author = source["analyst"]
    fields = [source["issuer_key"], ticker, author["source"], author["facts"],
              author["review"], source["preliminary_metrics"]]
    return hashlib.sha256(json.dumps(fields, sort_keys=True, allow_nan=False).encode()).hexdigest()


def build(data, hypotheses, *, notes=None):
    if notes is None:
        path = Path(__file__).parents[1] / "data/portfolio_evidence_review_2026_12_30.json"
        notes = json.loads(path.read_text())
    for item in (data, hypotheses, notes):
        if item.get("research_only") is not True or item.get("trading_enabled") is not False:
            raise ValueError("review_only")
    sources = {i["issuer_key"]:i for i in data["rows"]}
    reviews = {(r["ticker"],r["packet_sha256"]):r for r in notes["reviews"]}
    if len(sources) != len(data["rows"]) or len(reviews) != len(notes["reviews"]):
        raise ValueError("duplicate_evidence")
    rows = []
    for h in hypotheses["rows"]:
        if h["hypothesis"] not in ("LONG_RESEARCH","SHORT_RESEARCH"):
            continue
        key,t = h["issuer_key"],h["ticker"]
        source = sources[key]
        metrics = source["preliminary_metrics"]
        if (t not in source["tickers"] or metrics["ticker"] != t or metrics["issuer_key"] != key
                or h.get("execution_allowed") is not False or source.get("execution_allowed") is not False):
            raise ValueError("research_identity")
        author = source.get("analyst")
        status = "no_author"
        note = None
        fingerprint = None
        if author:
            if author["issuer_key"] != key or author["review"]["ticker"] != t:
                raise ValueError("author_identity")
            if author["source"].get("diagnostic_only") is True:
                status = "diagnostic_only"
            else:
                fingerprint = packet_id(source,t)
                note = reviews.get((t,fingerprint))
                if note and note["verdict"] != "needs_evidence":
                    raise ValueError("non_promoting_review_required")
                status = "needs_evidence" if note else "awaiting_review"
        elif source.get("diagnostic_analyst"):
            status = "diagnostic_only"
        rows.append(dict(ticker=t,issuer_key=key,status=status,packet_sha256=fingerprint,
                         metric_gaps=metrics["reasons"],note=note,
                         gate_pass=False,execution_allowed=False))
    return dict(research_only=True,trading_enabled=False,reviewer=notes["reviewer"],scope=notes["scope"],
                source_run=notes["source_run"],counts=dict(Counter(r["status"] for r in rows)),rows=rows)
