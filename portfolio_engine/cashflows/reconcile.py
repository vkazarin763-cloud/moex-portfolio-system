"""Cross-check RFSD with a pinned public GIR BO snapshot, without requesting PDFs."""
import json
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from ..paper.market import checkpoint
from .rfsd import CODES, FILES, source

FNS_SHA = "d209312ddd4e26525fec83e767a9ad091f03ebf0d7629274e4172443da4b4dc8"
CACHE = Path("docs/portfolio/data/rfsd.json")
FORMS = {"1":("balance","0710001"), "2":("financialResult","0710002"), "4":("fundsMovement","0710005")}


def load_projection():
    raw = CACHE.read_bytes()
    data = json.loads(raw)
    if data["trading_enabled"] is not False or data["basis"] != "RAS_legal_entity":
        raise ValueError("Wrong scope")
    parts = {p["year"]:p for p in data["partitions"]}
    if len(parts) != len(data["partitions"]) or set(parts) != set(FILES):
        raise ValueError("Unexpected partitions")
    for year, p in parts.items():
        if p["source"] != source(year) or p["sha256"] != FILES[year][1]:
            raise ValueError("Source mismatch")
    return parts, sha256(raw).hexdigest()


def compare(rf, report, code):
    form, okud = FORMS[code[0]]
    if str(report["forms"].get(form)) != okud:
        return "missing_form"
    value = report["financial_fields"]["raw_values"].get(form+".current"+code)
    if value is None:
        return "missing_field"
    other = rf.get("line_"+code)
    if other is None:
        return "missing_secondary"
    a, b = Decimal(str(value)), Decimal(str(other))
    if not a.is_finite() or not b.is_finite():
        raise ValueError("Nonfinite amount")
    if a == b:
        return "equal"
    if code in ("4120","4221") and a > 0 and b == -a:
        return "opposite_payment_sign"
    return "different"


def reconcile(data, parts):
    expected = {g["issuer_key"]:g["tickers"] for g in checkpoint()["identity"]["issuer_groups"]}
    if (data["research_only"] is not True or data["trading_enabled"] is not False
            or len(data["rows"]) != len(expected)
            or expected != {r["issuer_key"]:r["tickers"] for r in data["rows"]}):
        raise ValueError("Inventory mismatch")
    records = []
    for issuer in data["rows"]:
        key = issuer["issuer_key"]
        for p in issuer["reports"]:
            year = int(p["period"])
            if year not in parts or p["basis"] != "RAS_legal_entity":
                continue
            if sum(x["period"] == p["period"] for x in issuer["reports"]) != 1:
                continue
            published = p["publication_date"]
            if published and not date(year,12,31) < date.fromisoformat(published) <= date.fromisoformat((issuer.get("observed_at") or data["observed_at"])[:10]):
                published = None
            rf = parts[year]["rows"].get(key,{})
            checks = {code:compare(rf,p,code) for code in CODES}
            records.append(dict(issuer_key=key, year=year, published_correction_date=published,
                                organization_id=issuer["organization_id"], correction_id=p["correction_id"],
                                observed_at=issuer.get("observed_at"), snapshot_at=data["observed_at"], reports_sha256=issuer["reports_sha256"],
                                checks=checks))
    return sorted(records,key=lambda r:(r["year"],r["issuer_key"]))


def main():
    raw = Path("fns_disclosure_probe.json").read_bytes()
    if sha256(raw).hexdigest() != FNS_SHA:
        raise ValueError("Changed GIR BO artifact")
    parts, digest = load_projection()
    rows = reconcile(json.loads(raw),parts)
    payload = dict(source_run=50585801198, fns_sha256=FNS_SHA, projection_sha256=digest, records=rows)
    Path("gir_checks.json").write_text(json.dumps(payload,indent=1,sort_keys=True)+"\n")
    # Compact public audit trail, no raw statement amounts, private news or accounts.
    for r in rows:
        print("GIR_CHECK",json.dumps(r,sort_keys=True,separators=(",",":")))
    print("CASH digest",sha256(Path("gir_checks.json").read_bytes()).hexdigest(),len(rows))


if __name__ == "__main__":
    main()
