"""Read-only selection of pending archive reproductions; no approval or orders."""
from datetime import date
from .integrated_issuer_research import record_revision

def select(state, audit, priority, today, limit=10, *, held=None):
    held = set(held or ())
    if not 0 <= limit <= 10:
        raise ValueError("limit")
    rows = []
    for key, row in state["progress"].items():
        if row.get("approved") is not False or row.get("eligible") is not False:
            raise ValueError("unexpected promotion")
        if (row.get("issues") or row.get("error") or "ocr" in row
                or not row.get("ifrs_indicator") or not row.get("identity_candidate")
                or not row.get("observations")):
            continue
        revision = record_revision(row)
        previous = audit.get(key, {})
        if previous.get("revision") == revision and previous.get("status") == "reproduced":
            continue
        year, months = row["year"], row["months"]
        if months not in (3, 6, 9, 12):
            continue
        from calendar import monthrange
        end = date(year, months, monthrange(year, months)[1])
        if not 0 <= (today - end).days <= 210:
            continue
        metrics = set(row["observations"])
        axes = int("revenue" in metrics) + int("cfo" in metrics)
        rows.append(dict(key=key, issuer_key=row["issuer"], ticker=row["ticker"],
                         revision=revision, period_end=end.isoformat(),
                         priority=row["issuer"] in priority or row["issuer"] in held, held=row["issuer"] in held, axes=axes,
                         status="pending_reproduction", eligible=False))
    rows.sort(key=lambda r: (not r["held"], not r["priority"], -r["axes"],
                             -date.fromisoformat(r["period_end"]).toordinal(), r["key"]))
    return rows[:limit]
