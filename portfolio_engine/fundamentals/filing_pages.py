"""Historical source review. No forecast, independent opinion or eligibility."""
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

SOURCE = Path(__file__).parents[1]/"data/filing-pages-20261231.json"
REPORTED_PIN = "74bdd36fb7acf48edae3d812e513d147f6623ca50d29b6d9db07aae2facd6c23"

PIN = "01740a00e61981884e81f71f19d9e016330d44199d97102c9b1533a7ab704ecd"

def ledger():
    raw = SOURCE.read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("source revision")
    d = json.loads(raw)
    for row in d["rows"]:
        for m in row["metrics"]:
            pct = Decimal(100)*(m["current"]-m["prior"])/m["prior"]
            if pct.quantize(Decimal("0.01")) != Decimal(m["change_pct"]):
                raise ValueError("comparison")
    return d


def review(pair, ticker, document, cutoff):
    if not pair or cutoff < datetime.fromisoformat(document["observed_at"]):
        return None
    row = next((r for r in document["rows"] if r["ticker"] == ticker),None)
    if not row:
        return None
    from .filing_pairs import record_revision
    packet, source = pair["packet"], pair["source"]
    if (packet["ticker"] != ticker or pair["packet_sha256"] != record_revision(packet)
            or source["diagnostic_only"] is not True or source["url"] != row["source_url"]
            or source["period_end"] != row["period_end"] or len(packet["facts"]) != 2):
        return None
    for fact in packet["facts"]:
        data = fact["data"]
        for obj in (source,packet,data):
            for field in ("scope","comparison_end","ticker"):
                if field in obj and obj[field] != row[field]:
                    return None
        if (data["pdf_sha256"] != row["pdf_sha256"] or data["source_url"] != row["source_url"]
                or data["period_end"] != row["period_end"] or data["unit"] != "million RUB"):
            return None
        # Different lines (CFO, profit vs attributable profit) are not interchangeable.
        for m in row["metrics"]:
            if data["metric"] == m["name"]:
                factor = 1000 if row["unit"] == "RUB_thousand" else 1
                if any(Decimal(data[k])*factor != m[k] for k in ("current","prior")):
                    return None
    return dict(status="historical_document_review_only",observed_at=document["observed_at"],
                page_facts=row,route="lender_margin_and_credit_losses" if ticker=="ZAYM"
                else "verify_scope_and_recurring_income",independent_review=False,
                current=False,execution_allowed=False,gate_pass=False)


if __name__ == "__main__":
    data = ledger()
    print(json.dumps(dict(historical_documents=len(data["rows"]),
                     comparisons=sum(len(r["metrics"]) for r in data["rows"]),
                     eligible=0,verified_valuations=0)))
