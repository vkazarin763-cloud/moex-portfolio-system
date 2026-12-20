"""Reproducible, dated research observations. No capability to write trading state."""
import argparse
from collections import Counter
from datetime import date
from decimal import Decimal
import json
from pathlib import Path

from ..paper.market import checkpoint
from .rfsd import CODES, FLAGS
from .reconcile import FNS_SHA, load_projection


def amount(row, code):
    raw = row.get("line_"+code)
    if raw is None:
        return None
    if type(raw) not in (int,float) or not Decimal(str(raw)).is_finite():
        raise ValueError("Invalid financial amount")
    return Decimal(str(raw))


def analyze(row, record, year):
    """Require exact CFO bridge, matching filing, signed purchase and a dated revision."""
    if not row:
        return "missing_in_RFSD", {}
    if row.get("imputed") != 0:
        return "imputed_or_unknown", {}
    if row.get("filed") != 1:
        return "not_filed", {}
    checks = record.get("checks",{})
    published = record.get("published_correction_date")
    if published and date.fromisoformat(published) <= date(year,12,31):
        raise ValueError("Impossible publication date")
    metrics = {}
    for code, name in CODES.items():
        value = amount(row, code)
        if value is None:
            continue
        match = checks.get(code,"not_compared")
        dated = match in ("equal","opposite_payment_sign")
        metrics[name] = dict(value=str(value), method="RFSD line_"+code, comparison=match,
                             published_at=published if dated else None)
    if any(row.get(k) != v for k,v in dict(articulated=1,outlier=0,financial=0,simplified=0).items()):
        return "quality_or_scope", metrics
    cfo, receipts, payments, purchases = [amount(row,k) for k in ("4100","4110","4120","4221")]
    if None in (cfo,receipts,payments,purchases):
        return "missing_cash_lines", metrics
    if receipts < 0 or payments > 0 or purchases > 0:
        return "unexpected_sign", metrics
    if receipts+payments != cfo:
        return "cash_bridge_difference", metrics
    if not published:
        return "undated", metrics
    if checks.get("4100") != "equal" or checks.get("4221") not in ("equal","opposite_payment_sign"):
        return "filing_not_matched", metrics
    metrics["fcf_proxy"] = dict(value=str(cfo+purchases), method="4100 + signed 4221 (RFSD)",
                                comparison="derived_from_matched_inputs", published_at=published)
    return "matched_research_proxy", metrics


def build(parts, records):
    result, summary = [], {}
    groups = checkpoint()["identity"]["issuer_groups"]
    lookup = {(r["year"],r["issuer_key"]):r for r in records}
    if len(lookup) != len(records):
        raise ValueError("Duplicate correction")
    for year, part in sorted(parts.items()):
        counts = Counter()
        for g in groups:
            key = g["issuer_key"]
            row = part["rows"].get(key,{})
            record = lookup.get((year,key),{})
            status, metrics = analyze(row,record,year)
            counts[status] += 1
            filing = None
            if record:
                oid = record["organization_id"]
                filing = dict(url=f"https://bo.nalog.gov.ru/nbo/organizations/{oid}/bfo/",
                              **{k:v for k,v in record.items() if k not in ("checks","year","issuer_key")})
            result.append(dict(issuer_key=key, tickers=g["tickers"], status=status, metrics=metrics,
                               period_start=f"{year}-01-01", period_end=f"{year}-12-31",
                               basis="RAS_legal_entity", source=part["source"], sha256=part["sha256"],
                               extracted_at=part["extracted_at"], filing=filing,
                               currency="RUB", unit="thousand", original_okei_verified=False,
                               flags={k:row.get(k) for k in FLAGS}, eligible=False))
        summary[year] = dict(counts)
    return dict(research_only=True, trading_enabled=False, summary=summary, observations=result,
                attribution="RFSD, Bondarkov, Ledenev & Skougarevskiy. CC BY 4.0. Selected and derived data.",
                limitations=["Publication refers to the matching GIR BO correction, not the original filing or RFSD release.",
                             "RFSD harmonizes values. Not point-in-time. Original scale not verified.",
                             "4221 is a broad asset purchase line. Proxy is not IFRS group FCF or FCFE."])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--checks",type=Path,default=Path("docs/portfolio/data/gir_checks.json"))
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    parts, digest = load_projection()
    data = json.loads(args.checks.read_text())
    if data["projection_sha256"] != digest or data["fns_sha256"] != FNS_SHA:
        raise ValueError("Checks belong to another snapshot")
    ledger = build(parts,data["records"])
    ledger.update(projection_sha256=digest, fns_sha256=FNS_SHA)
    args.output.write_text(json.dumps(ledger,sort_keys=True,ensure_ascii=False,allow_nan=False)+"\n")
    print("CASH ledger",ledger["summary"])


if __name__ == "__main__":
    main()
