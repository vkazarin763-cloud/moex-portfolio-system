"""Diagnostic replay from original public bytes; never promotes archive status."""
from .integrated_issuer_research import record_revision
from ..cashflows.disclosure import Cache
from ..cashflows.statements import pdf_pages
from ..cashflows.statement_rows import extract_rows, identity
from ..cashflows.reprocess import aliases

def replay(state, queue, folder):
    cache = Cache(folder)
    names = aliases(state["index"])
    results = []
    for item in queue[:10]:
        key = item["key"]
        out = dict(key=key, ticker=item["ticker"], revision=item["revision"],
                   status="pending", eligible=False, approved=False)
        try:
            row = state["progress"][key]
            if record_revision(row) != item["revision"]:
                raise ValueError("record revision")
            if row["eligible"] is not False or row["approved"] is not False:
                raise ValueError("unexpected promotion")
            raw, meta = cache.read(row["source"]["url"])
            if meta["sha256"] != row["source"]["sha256"]:
                raise ValueError("source revision")
            digest, pages = pdf_pages(raw)
            if digest != row["pdf_sha256"]:
                raise ValueError("PDF revision")
            if not identity(pages, row["issuer"].split(":")[1], names[row["issuer"]]):
                raise ValueError("identity")
            values, issues = extract_rows(pages, row["year"], row["months"])
            expected = row["observations"]
            out.update(source_sha256=meta["sha256"], pdf_sha256=digest,
                       matched=sorted(k for k in expected if values.get(k)==expected[k]),
                       mismatched=sorted(k for k in expected if values.get(k)!=expected[k]),
                       issues=issues)
            out["status"] = "exact_extraction_match" if values==expected and not issues else "review_required"
        except Exception as exc:
            out.update(status="replay_failed", error=type(exc).__name__)
        results.append(out)
    return results
