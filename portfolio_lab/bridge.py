"""Read-only import of main's limited-scope current-market-cycle output."""
import argparse
import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from zipfile import ZipFile

from .sessions import digest


def load_cycle(path, symbols, now):
    if isinstance(path, bytes):
        raw = path
    elif path.suffix == ".zip":
        with ZipFile(path) as z:
            name = "current_market_cycle.json"
            if z.namelist().count(name) != 1 or z.getinfo(name).file_size > 16_000_000:
                raise ValueError("unexpected archive")
            raw = z.read(name)
    else:
        raw = path.read_bytes()
    data = json.loads(raw)
    if data["research_only"] is not True or data["trading_enabled"] is not False:
        raise ValueError("wrong scope")
    observed = datetime.fromisoformat(data["observed_at"])
    news = data["sources"]["news"]
    end = datetime.fromisoformat(news["end"]) if news.get("end") else None
    if observed > now or (end and end > observed):
        raise ValueError("future source")
    hashes = data["source_sha256"]
    for name in ("market_packet", "baseline", "identity", "versioned_checkpoint"):
        if not re.fullmatch("[0-9a-f]{64}", hashes[name]):
            raise ValueError("bad upstream digest")
    coverage = {}
    for row in data["rows"]:
        for k in set(symbols).intersection(row["tickers"]):
            if k in coverage:
                raise ValueError("ambiguous issuer")
            period = date.fromisoformat(row["financial_period_end"]) if row.get("financial_period_end") else None
            if period and period > observed.date():
                raise ValueError("future period")
            coverage[k] = dict(period=period.isoformat() if period else None,
                               report_age_days=(now.date()-period).days if period else None,
                               review=bool(row["news_reporting_watch"] or row["index_document_watch"]
                                           or row["financial_fields_to_verify"]),
                               news_covered=k in news.get("coverage", {}),
                               report_promoted=False)
    status = "limited"
    if not end or news["status"] != "complete" or data["status"] != "complete_within_limited_source_scope":
        status = "unknown"
    elif (now-end).total_seconds() > 21600:
        status = "stale"
    elif len(coverage) != len(symbols) or any(not r["news_covered"] for r in coverage.values()):
        status = "unknown"
    elif any(r["review"] for r in coverage.values()):
        status = "review_required"
    return dict(sha256=hashlib.sha256(raw).hexdigest(), observed_at=observed.isoformat(),
                news_end=end.isoformat() if end else None, status=status, coverage=coverage,
                missing=sorted(set(symbols)-coverage.keys()), decision_eligible=False)


def check_support(s, assets):
    """Match each claim to content, independently of its status flag."""
    if s["mode"] == "synthetic":
        return None
    if s.get("import_error"):
        return "invalid_source"
    source = s.get("main_cycle")
    if source and source["status"] != "limited":
        return "main_source_unavailable_or_review"
    if not s.get("tariff") or not s.get("regime"):
        return "missing_reviewed_packet"
    if s.get("depth_unit") != "lots":
        return "unknown_depth_unit"
    tariff = s["tariff"]
    if tariff.get("hash") != digest({k:v for k,v in tariff.items() if k not in ("hash", "verified")}):
        return "unbound_tariff"
    for symbol, asset in assets.items():
        if not asset.get("assessment") or not asset.get("evidence"):
            return "missing_assessment"
        for key in ("news", "report", "assessment", "regime"):
            e = asset["evidence"][key]
            content = e.get("content")
            if not content or content.get("symbol") != symbol or digest(content) != e["hash"]:
                return "unbound_evidence"
            if key in ("report", "news") and not content.get("value"):
                return "empty_source"
            if key == "assessment" and content.get("value") != asset["assessment"]:
                return "assessment_mismatch"
            if key == "regime" and content.get("value") != s["regime"]:
                return "regime_mismatch"
            if source and content.get("cycle_sha256") != source["sha256"]:
                return "revision_mismatch"
    return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--symbols", required=True)
    args = parser.parse_args()
    print(json.dumps(load_cycle(args.path, args.symbols.split(","), datetime.now(timezone.utc)), indent=2))
